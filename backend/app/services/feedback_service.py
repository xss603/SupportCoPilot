"""Golden few-shot feedback loop: capture, redaction and prompt injection.

The workbench lets a reviewer approve an AI draft with a human edit and/or
corrected category / priority / labels.  Those corrections are persisted as
``golden_examples`` rows and re-injected into subsequent triage prompts as
few-shot guidance for semantically similar issues.

Every piece of human-supplied text is passed through the typed redaction masks
documented in ``docs/THREAT_MODEL.md`` (T4) before it is stored or embedded, so
secrets/PII never survive into PostgreSQL or a later LLM prompt.
"""

from __future__ import annotations

import difflib
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import GoldenExample, Issue, TriageAssessment
from app.rag.embeddings import embedding_service

# Maximum number of golden examples injected in a single triage prompt.
GOLDEN_EXAMPLE_TOP_K = 5
# Minimum cosine similarity before an example is considered relevant.
GOLDEN_EXAMPLE_MIN_SIMILARITY = 0.60
# Hard caps so a pathological human edit cannot blow up the prompt / DB row.
_MAX_EXCERPT_CHARS = 1500
_MAX_REPLY_CHARS = 4000

# ---------------------------------------------------------------------------
# Typed redaction (T4)
# ---------------------------------------------------------------------------

_GITLAB_TOKEN_RE = re.compile(
    r"(?:glpat|gloas|gldt|glrt)-[A-Za-z0-9_-]{20,}|GR1348941[A-Za-z0-9_-]{20,}"
)
_AWS_KEY_RE = re.compile(r"(?:AKIA|ASIA)[0-9A-Z]{16}")
_PRIVATE_KEY_RE = re.compile(
    r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY-----[\s\S]*?-----END .*?PRIVATE KEY-----"
)
_JWT_RE = re.compile(r"eyJ[A-Za-z0-9_-]+\.eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")
_BEARER_RE = re.compile(r"Bearer\s+[A-Za-z0-9._~+/=-]{16,}")
_DB_DSN_RE = re.compile(
    r"(?:postgres(?:ql)?|mysql|mongodb|redis|amqp)(?:\+[a-z0-9]+)?://[^:\s]+:[^@\s]+@"
)
# Keyword names that mark the *following* value as a credential.  JSON/YAML
# writes these as ``"password": "..."`` (quoted key and value) or
# ``password: ...`` / ``password=...`` (bare), including inside fenced code
# blocks; all three shapes must be masked.
_SECRET_KEYWORD_PATTERN = (
    r"(?:private[_-]?key|client[_-]?secret|access[_-]?key|api[_-]?key|"
    r"access[_-]?token|refresh[_-]?token|session[_-]?token|auth[_-]?token|"
    r"gitlab[_-]?token|password|passwd|pwd|secret|token)"
)

_GENERIC_SECRET_RE = re.compile(
    rf"""
    (?P<key>["']?{_SECRET_KEYWORD_PATTERN}["']?)   # key, optionally JSON/YAML-quoted
    (?P<sep>\s*[:=]\s*)                            # key/value separator
    (?P<value>
        (?!"?\[REDACTED:)                         # never re-mask a typed mask
        (?:
            "[^"\n]{{3,}}"                        # double-quoted JSON value
            | '[^'\n]{{3,}}'                       # single-quoted value
            | [^\s"',}}{{]{{6,}}                   # bare YAML/INI/env value
        )
    )
    """,
    re.IGNORECASE | re.VERBOSE,
)
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")

# Ordered so that the most specific patterns win before the generic ones.
_REDACTION_RULES: Sequence[Tuple[re.Pattern[str], str]] = (
    (_PRIVATE_KEY_RE, "[REDACTED:PRIVATE_KEY]"),
    (_JWT_RE, "[REDACTED:JWT]"),
    (_BEARER_RE, "Bearer [REDACTED:TOKEN]"),
    (_GITLAB_TOKEN_RE, "[REDACTED:GITLAB_TOKEN]"),
    (_AWS_KEY_RE, "[REDACTED:AWS_KEY]"),
    (_DB_DSN_RE, "[REDACTED:DB_DSN]"),
    # Keep the key/separator so nested JSON/YAML stays readable and the mask is
    # still visible where the value used to be.
    (_GENERIC_SECRET_RE, r"\g<key>\g<sep>[REDACTED:SECRET]"),
    (_EMAIL_RE, "[REDACTED:EMAIL]"),
)


def redact_text(raw: Optional[str]) -> str:
    """Apply all typed T4 redaction masks to ``raw`` (never raises)."""
    if not raw:
        return ""
    text = str(raw)
    for pattern, replacement in _REDACTION_RULES:
        text = pattern.sub(replacement, text)
    return text


def contains_sensitive_data(raw: Optional[str]) -> bool:
    """Return True when ``raw`` matches at least one redaction pattern."""
    if not raw:
        return False
    return any(pattern.search(str(raw)) for pattern, _ in _REDACTION_RULES)


# ---------------------------------------------------------------------------
# Diff summary
# ---------------------------------------------------------------------------


def build_diff_summary(original: Optional[str], edited: Optional[str]) -> str:
    """Return a compact, human-readable description of the human edit."""
    original_text = (original or "").strip()
    edited_text = (edited or "").strip()

    if not edited_text:
        return "Human override applied without a reply edit"
    if not original_text:
        return f"Human supplied a new reply ({len(edited_text)} chars)"

    if original_text == edited_text:
        return "No textual change to the AI draft"

    diff_lines = list(
        difflib.unified_diff(
            original_text.splitlines(),
            edited_text.splitlines(),
            fromfile="ai_draft",
            tofile="human_edited",
            lineterm="",
            n=0,
        )
    )
    added = sum(1 for line in diff_lines if line.startswith("+") and not line.startswith("+++"))
    removed = sum(1 for line in diff_lines if line.startswith("-") and not line.startswith("---"))

    changed_snippets = [
        line[1:].strip()
        for line in diff_lines
        if (line.startswith("+") or line.startswith("-"))
        and not line.startswith("+++")
        and not line.startswith("---")
        and line[1:].strip()
    ]
    preview = " | ".join(changed_snippets)[:300]
    summary = f"Human edited AI draft: +{added} / -{removed} lines"
    if preview:
        summary += f"; changes: {preview}"
    return summary[:1000]


# ---------------------------------------------------------------------------
# Golden example capture
# ---------------------------------------------------------------------------


def _issue_excerpt(issue: Issue) -> str:
    raw = issue.sanitized_description or issue.description or ""
    return redact_text(raw)[:_MAX_EXCERPT_CHARS]


async def _safe_embedding(text: str) -> Optional[List[float]]:
    try:
        embedding = await embedding_service.get_embedding(text)
        return list(embedding) if embedding else None
    except Exception as exc:  # pragma: no cover - embedding outage is non-fatal
        print(f"Notice: golden example embedding skipped ({exc}).")
        return None


async def capture_golden_example(
    db: AsyncSession,
    triage: TriageAssessment,
    issue: Issue,
    *,
    edited_reply: Optional[str] = None,
    override_category: Optional[str] = None,
    override_priority: Optional[str] = None,
    custom_labels: Optional[Iterable[str]] = None,
    created_by: str = "user:reviewer",
) -> Optional[GoldenExample]:
    """Persist a golden example for a human-approved triage correction.

    Returns the created row, or ``None`` when the approval carried no human
    signal (identical draft and no overrides) — approving the untouched AI
    draft must not create redundant few-shot examples.
    """
    original_reply = triage.draft_reply_markdown or ""
    edited_text = (edited_reply or "").strip()
    reply_changed = bool(edited_text) and edited_text != original_reply.strip()

    labels_override = [str(label) for label in (custom_labels or []) if str(label).strip()]

    has_override = bool(override_category or override_priority or labels_override)
    if not reply_changed and not has_override:
        return None

    final_category = override_category or triage.category
    final_priority = override_priority or triage.priority
    original_labels = list(triage.suggested_labels or [])
    final_labels = sorted({*original_labels, *labels_override}) if labels_override else original_labels

    stored_original_reply = redact_text(original_reply)[:_MAX_REPLY_CHARS]
    stored_edited_reply = redact_text(edited_text or original_reply)[:_MAX_REPLY_CHARS]

    excerpt = _issue_excerpt(issue)
    issue_title = redact_text(issue.title)[:500]

    embedding = await _safe_embedding(f"{issue_title}\n{excerpt}")

    example = GoldenExample(
        issue_id=issue.id,
        triage_id=triage.id,
        issue_title=issue_title,
        sanitized_issue_excerpt=excerpt,
        original_category=triage.category,
        final_category=final_category,
        original_priority=triage.priority,
        final_priority=final_priority,
        original_labels=original_labels,
        final_labels=final_labels,
        original_reply=stored_original_reply,
        edited_reply=stored_edited_reply,
        diff_summary=build_diff_summary(original_reply, edited_text or original_reply),
        created_by=created_by,
        embedding=embedding,
    )
    db.add(example)
    await db.flush()

    # Reflect the operator's correction on the assessment so the queue shows it.
    if override_category:
        triage.category = override_category
    if override_priority:
        triage.priority = override_priority
    if labels_override:
        triage.suggested_labels = final_labels
    if override_priority:
        issue.priority = override_priority

    return example


# ---------------------------------------------------------------------------
# Retrieval + prompt formatting
# ---------------------------------------------------------------------------


async def get_relevant_golden_examples(
    db: AsyncSession,
    query_text: str,
    *,
    top_k: int = GOLDEN_EXAMPLE_TOP_K,
    min_similarity: float = GOLDEN_EXAMPLE_MIN_SIMILARITY,
) -> List[GoldenExample]:
    """Return up to ``top_k`` golden examples most similar to ``query_text``."""
    if top_k <= 0:
        return []

    query_embedding = await _safe_embedding(query_text)
    if query_embedding is not None:
        distance = GoldenExample.embedding.cosine_distance(query_embedding)
        stmt = (
            select(GoldenExample, distance.label("distance"))
            .where(GoldenExample.embedding.isnot(None))
            .order_by(distance)
            .limit(top_k)
        )
        rows = (await db.execute(stmt)).all()
        selected: List[GoldenExample] = []
        for example, dist in rows:
            similarity = 1.0 - float(dist) if dist is not None else 0.0
            if similarity >= min_similarity:
                selected.append(example)
        if selected:
            return selected[:top_k]

    # Fallback (no embeddings stored yet / embedding outage): most recent.
    stmt = select(GoldenExample).order_by(GoldenExample.created_at.desc()).limit(top_k)
    rows = (await db.execute(stmt)).scalars().all()
    return list(rows)


def format_golden_examples_for_prompt(examples: Sequence[GoldenExample]) -> str:
    """Render golden examples as a prompt section (empty string when none)."""
    if not examples:
        return ""
    blocks: List[str] = []
    for idx, example in enumerate(examples, 1):
        block = (
            f"\n[Example {idx}] Issue: {example.issue_title}\n"
            f"Final classification: category={example.final_category}, "
            f"priority={example.final_priority}, labels={', '.join(example.final_labels or []) or 'None'}\n"
            f"Human-approved response:\n{(example.edited_reply or '').strip()}\n"
        )
        blocks.append(block)
    return "".join(blocks)


async def build_golden_examples_prompt(title: str, description: str) -> str:
    """Fetch relevant golden examples in their own session and format them.

    Called from :class:`~app.services.llm_client.LLMClient` right before the
    prompt is sent, so the triage pipeline automatically benefits from human
    corrections without threading an extra dependency through the service.
    """
    from app.db.session import async_session_factory

    query = f"{title}\n{(description or '')[:500]}"
    try:
        async with async_session_factory() as db:
            examples = await get_relevant_golden_examples(db, query)
            return format_golden_examples_for_prompt(examples)
    except Exception as exc:  # pragma: no cover - retrieval must never break triage
        print(f"Notice: golden example injection skipped ({exc}).")
        return ""


__all__ = [
    "GOLDEN_EXAMPLE_TOP_K",
    "GOLDEN_EXAMPLE_MIN_SIMILARITY",
    "build_diff_summary",
    "build_golden_examples_prompt",
    "capture_golden_example",
    "contains_sensitive_data",
    "format_golden_examples_for_prompt",
    "get_relevant_golden_examples",
    "redact_text",
]
