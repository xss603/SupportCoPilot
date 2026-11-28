import os
import glob
import re
from html import unescape
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete
from app.models.entities import DocChunk, CrawlerSyncRun, utc_now
from app.rag.embeddings import embedding_service
from app.rag.ssrf_guard import (
    MAX_REDIRECTS,
    REDIRECT_STATUS_CODES,
    SSRFValidationError,
    validate_crawl_url,
)
from app.core.config import settings

MAX_PAGES_PER_RUN = 20
# Request-time from settings: some CDNs reject unknown user agents.
USER_AGENT = "GitLabPlatformSupportCrawler/1.0"


class CrawlerError(RuntimeError):
    """Raised when a crawl cannot complete (surfaced as a failed CrawlerSyncRun)."""


def _runbooks_dir() -> Optional[str]:
    """Locate the local runbooks directory from a few plausible working dirs."""
    candidates = [
        os.environ.get("RUNBOOKS_DIR"),
        "../runbooks",
        "./runbooks",
        str(Path(__file__).resolve().parents[3] / "runbooks"),
        str(Path(__file__).resolve().parents[2] / "runbooks"),
    ]
    for candidate in candidates:
        if not candidate:
            continue
        resolved = os.path.abspath(candidate)
        if os.path.isdir(resolved):
            return resolved
    return None


class DocsCrawler:
    def __init__(self):
        self.chunk_size = 1000
        self.chunk_overlap = 150

    # ------------------------------------------------------------------ utils
    def chunk_text(self, text: str, header: Optional[str] = None) -> List[str]:
        """Split text into overlapping chunks, preserving sentence boundaries where possible."""
        lines = text.split("\n\n")
        chunks: List[str] = []
        current = ""

        prefix = f"### {header}\n" if header else ""

        for line in lines:
            line_str = line.strip()
            if not line_str:
                continue

            if len(current) + len(line_str) < self.chunk_size:
                current += line_str + "\n\n"
            else:
                if current:
                    chunks.append((prefix + current).strip())
                current = line_str[-self.chunk_overlap:] if len(line_str) > self.chunk_overlap else line_str + "\n\n"

        if current.strip():
            chunks.append((prefix + current).strip())

        return chunks if chunks else [text[: self.chunk_size]]

    def _extract_markdown_sections(self, content: str) -> List[Tuple[str, str]]:
        sections: List[Tuple[str, str]] = []
        current_header = "Overview"
        buffer: List[str] = []

        def flush() -> None:
            body = "\n".join(buffer).strip()
            if body:
                sections.append((current_header, body))
            buffer.clear()

        for raw_line in content.splitlines():
            line = raw_line.rstrip()
            heading = re.match(r"^(#{1,3})\s+(.*)$", line.strip())
            if heading:
                flush()
                current_header = heading.group(2).strip() or "Overview"
            else:
                buffer.append(line)
        flush()
        return sections

    def _extract_html_sections(self, html: str) -> Tuple[str, List[Tuple[str, str]]]:
        soup = BeautifulSoup(html, "html.parser")
        for el in soup(["script", "style", "nav", "footer", "header", "noscript"]):
            el.decompose()

        page_title = (
            soup.title.string.strip()
            if soup.title and soup.title.string
            else "Documentation"
        )

        content_el = soup.find("article") or soup.find("main") or soup.body
        if not content_el:
            return page_title, []

        sections: List[Tuple[str, str]] = []
        current_header = page_title
        current_body: List[str] = []

        for child in content_el.descendants:
            if getattr(child, "name", None) in ("h1", "h2", "h3"):
                if current_body:
                    sections.append((current_header, " ".join(current_body)))
                    current_body = []
                current_header = child.get_text(strip=True) or current_header
            elif getattr(child, "name", None) in ("p", "li", "pre", "code", "td"):
                text = child.get_text(strip=True)
                if text and len(text) > 10:
                    current_body.append(text)

        if current_body:
            sections.append((current_header, " ".join(current_body)))
        if not sections:
            body = content_el.get_text(separator=" ", strip=True).strip()
            if body:
                sections.append((page_title, body))
        return page_title, sections

    # --------------------------------------------------------------- fetching
    async def _fetch(self, client: httpx.AsyncClient, url: str) -> httpx.Response:
        """GET ``url`` validating the SSRF policy on the initial URL and every redirect."""
        current = url
        for _hop in range(MAX_REDIRECTS + 1):
            validate_crawl_url(current)
            try:
                response = await client.get(
                current,
                headers={"User-Agent": settings.CRAWLER_USER_AGENT or USER_AGENT},
            )
            except httpx.HTTPError as exc:
                raise CrawlerError(f"Failed to fetch {current}: {exc}") from exc

            if response.status_code in REDIRECT_STATUS_CODES:
                location = response.headers.get("location")
                if not location:
                    raise CrawlerError(f"Redirect from {current} without Location header")
                current = urljoin(current, location)
                continue
            return response
        raise CrawlerError(f"Too many redirects while crawling {url}")

    async def _discover_urls(
        self,
        client: httpx.AsyncClient,
        base_url: str,
    ) -> List[str]:
        """Discover crawl targets from the site sitemap, falling back to index links."""
        discovered: List[str] = []
        sitemap_url = base_url.rstrip("/") + "/sitemap.xml"
        try:
            response = await self._fetch(client, sitemap_url)
            if response.status_code == 200 and "<urlset" in response.text:
                for loc in re.findall(r"<loc>\s*(.*?)\s*</loc>", response.text, re.DOTALL):
                    discovered.append(unescape(loc).strip())
        except (SSRFValidationError, CrawlerError):
            pass

        if not discovered:
            index_url = base_url.rstrip("/") + "/"
            try:
                response = await self._fetch(client, index_url)
                if response.status_code == 200:
                    soup = BeautifulSoup(response.text, "html.parser")
                    for el in soup(["script", "style", "nav", "footer", "header", "noscript"]):
                        el.decompose()
                    # Prefer the content region: site-wide navigation links would
                    # otherwise flood the corpus with product-landing noise.
                    scope = soup.find("article") or soup.find("main") or soup
                    for anchor in scope.find_all("a", href=True):
                        discovered.append(urljoin(index_url, anchor["href"]))
                    discovered.insert(0, index_url)
            except (SSRFValidationError, CrawlerError):
                pass

        # Keep only same-site, allowlisted http(s) URLs, deduplicated in order.
        base_host = (urlparse(base_url).hostname or "").lower()
        unique: List[str] = []
        seen = set()
        for candidate in discovered:
            parsed = urlparse(candidate)
            if parsed.scheme not in ("http", "https"):
                continue
            if (parsed.hostname or "").lower() != base_host:
                continue
            if parsed.path.lower().endswith((".xml", ".png", ".jpg", ".svg", ".css", ".js")):
                continue
            normalized = candidate.split("#", 1)[0].rstrip()
            if not normalized or normalized in seen:
                continue
            seen.add(normalized)
            unique.append(normalized)
            if len(unique) >= MAX_PAGES_PER_RUN:
                break
        return unique

    # ---------------------------------------------------------------- indexing
    async def _index_page(
        self,
        db: AsyncSession,
        client: httpx.AsyncClient,
        url: str,
        source_type: str,
    ) -> Tuple[bool, int]:
        response = await self._fetch(client, url)
        if response.status_code != 200:
            return False, 0

        content_type = (response.headers.get("content-type") or "").lower()
        raw = response.text
        if not raw.strip():
            return True, 0

        if "html" in content_type:
            page_title, sections = self._extract_html_sections(raw)
        else:
            page_title = url
            sections = self._extract_markdown_sections(raw)
            first_line = raw.splitlines()[0].strip() if raw.splitlines() else ""
            if first_line.startswith("#"):
                page_title = first_line.lstrip("#").strip() or page_title

        all_chunks: List[str] = []
        all_headers: List[str] = []
        for header, section_text in sections:
            for sub_chunk in self.chunk_text(section_text, header=header):
                if sub_chunk.strip():
                    all_chunks.append(sub_chunk)
                    all_headers.append(header)

        if not all_chunks:
            return True, 0

        embeddings = await embedding_service.get_embeddings_batch(all_chunks)

        # Scope the replace to this source type: the same URL can legitimately
        # be indexed by both Documentation and Academy crawls, and re-indexing
        # one must not delete the other's chunks.
        await db.execute(
            delete(DocChunk).where(
                DocChunk.source_url == url,
                DocChunk.source_type == source_type,
            )
        )
        for chunk, header, emb in zip(all_chunks, all_headers, embeddings):
            db.add(
                DocChunk(
                    source_type=source_type,
                    title=page_title[:500],
                    source_url=url,
                    section_header=(header or "")[:500],
                    content=chunk,
                    metadata_json={"url": url, "scraped_at": utc_now().isoformat()},
                    embedding=emb,
                )
            )
        await db.commit()
        return True, len(all_chunks)

    async def index_local_runbooks(self, db: AsyncSession, runbooks_dir: Optional[str] = None) -> int:
        """Scan local markdown runbooks and ingest into doc_chunks table."""
        resolved_dir = runbooks_dir or _runbooks_dir()
        if not resolved_dir or not os.path.exists(resolved_dir):
            return 0

        files = sorted(glob.glob(os.path.join(resolved_dir, "*.md")))
        indexed_count = 0

        for file_path in files:
            filename = os.path.basename(file_path)
            with open(file_path, "r", encoding="utf-8") as f:
                content = f.read()

            title = filename.replace(".md", "").replace("-", " ").title()
            first_line = content.split("\n")[0] if content else ""
            if first_line.startswith("#"):
                title = first_line.lstrip("#").strip()

            chunks = self.chunk_text(content, header=title)
            embeddings = await embedding_service.get_embeddings_batch(chunks)

            source_url = f"file://runbooks/{filename}"
            await db.execute(delete(DocChunk).where(DocChunk.source_url == source_url))

            for idx, (chunk, emb) in enumerate(zip(chunks, embeddings)):
                db.add(
                    DocChunk(
                        source_type="runbook",
                        title=title,
                        source_url=source_url,
                        section_header=f"Section {idx + 1}",
                        content=chunk,
                        metadata_json={"filename": filename, "chunk_index": idx},
                        embedding=emb,
                    )
                )
                indexed_count += 1

        await db.commit()
        return indexed_count

    async def crawl_web_page(self, db: AsyncSession, url: str, source_type: str = "documentation") -> int:
        """Crawl an individual web URL (e.g. from Documentation or Academy), parse semantic sections, and index."""
        try:
            async with httpx.AsyncClient(timeout=20.0, follow_redirects=False) as client:
                _fetched, indexed = await self._index_page(db, client, url, source_type)
                return indexed
        except SSRFValidationError as exc:
            print(f"Blocked crawl of {url}: {exc}")
            return 0

    # ------------------------------------------------------------ orchestration
    async def crawl_site(
        self,
        db: AsyncSession,
        base_url: str,
        source_type: str,
    ) -> Tuple[int, int]:
        validate_crawl_url(base_url)
        pages_crawled = 0
        chunks_indexed = 0
        errors: List[str] = []

        async with httpx.AsyncClient(timeout=20.0, follow_redirects=False) as client:
            targets = await self._discover_urls(client, base_url)
            if not targets:
                targets = [base_url]

            for url in targets:
                try:
                    fetched, indexed = await self._index_page(db, client, url, source_type)
                    if fetched:
                        pages_crawled += 1
                        chunks_indexed += indexed
                except SSRFValidationError:
                    raise
                except CrawlerError as exc:
                    errors.append(str(exc))
                except Exception as exc:  # keep crawling other pages
                    errors.append(f"{url}: {exc}")

        if pages_crawled == 0:
            detail = "; ".join(errors[:3]) or "no reachable pages discovered"
            raise CrawlerError(f"Crawl of {base_url} failed: {detail}")

        return pages_crawled, chunks_indexed

    async def execute_crawl(
        self,
        db: AsyncSession,
        run: CrawlerSyncRun,
        source_type: str,
        url: Optional[str] = None,
    ) -> CrawlerSyncRun:
        """Execute one crawl and persist its lifecycle onto ``run``."""
        run.status = "running"
        run.started_at = run.started_at or utc_now()
        run.finished_at = None
        run.error_message = None
        await db.commit()

        try:
            target_source_type = "runbook" if source_type == "runbooks" else source_type
            if source_type == "runbooks" and not url and not getattr(settings, "RUNBOOKS_BASE_URL", None):
                resolved_dir = _runbooks_dir()
                files = sorted(glob.glob(os.path.join(resolved_dir, "*.md"))) if resolved_dir and os.path.isdir(resolved_dir) else []
                chunks = await self.index_local_runbooks(db, resolved_dir) if resolved_dir and os.path.isdir(resolved_dir) else 0
                run.pages_crawled = len(files)
                run.chunks_indexed = chunks
            else:
                base_url = url or (
                    settings.DOCS_BASE_URL
                    if source_type == "documentation"
                    else (getattr(settings, "RUNBOOKS_BASE_URL", None) or settings.ACADEMY_BASE_URL)
                )
                pages, chunks = await self.crawl_site(db, base_url, target_source_type)
                run.pages_crawled = pages
                run.chunks_indexed = chunks
            run.status = "completed"
        except Exception as exc:
            run.status = "failed"
            run.error_message = str(exc)[:2000]
        run.finished_at = utc_now()
        await db.commit()
        await db.refresh(run)
        return run


docs_crawler = DocsCrawler()
