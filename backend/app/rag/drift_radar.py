"""Docs Drift Radar: cluster low-confidence / abstained triage outcomes.

When the hybrid retriever cannot ground an issue (RAG max score below the
abstention threshold) the missing knowledge is itself a signal: several issues
about the same undocumented topic indicate documentation drift.  This module
records those issues as :class:`DocsDriftCluster` rows, merging semantically
similar issues into a single cluster via centroid cosine similarity.
"""

from __future__ import annotations

import math
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.entities import DocsDriftCluster, Issue, IssueNote

# Fields on the cluster that are cheap to keep bounded.
MAX_SAMPLE_ISSUES = 50

_REDACTIONS: Sequence[tuple[re.Pattern[str], str]] = (
    (re.compile(r"glpat-[A-Za-z0-9_-]{6,}"), "[REDACTED_GITLAB_TOKEN]"),
    (re.compile(r"(?:gloas|gldt|glrt)-[A-Za-z0-9_-]{6,}"), "[REDACTED_GITLAB_TOKEN]"),
    (re.compile(r"GR1348941[A-Za-z0-9_-]{6,}"), "[REDACTED_GITLAB_TOKEN]"),
    (re.compile(r"(?:AKIA|ASIA)[0-9A-Z]{16}"), "[REDACTED_AWS_KEY]"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "[REDACTED_PRIVATE_KEY]"),
    (
        re.compile(r"eyJ[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]{6,}"),
        "[REDACTED_JWT]",
    ),
    (
        re.compile(r"(?:Authorization:\s*)?Bearer\s+[A-Za-z0-9._~+/=-]{16,}"),
        "[REDACTED_BEARER_TOKEN]",
    ),
    (
        re.compile(r"(?:postgres(?:ql)?|mysql|mongodb|redis|amqp)(?:\+[a-z0-9]+)?://[^:\s]+:[^@\s]+@"),
        "[REDACTED_DB_DSN]",
    ),
    (
        re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
        "[REDACTED_EMAIL]",
    ),
)


def redact_text(text: Optional[str]) -> str:
    """Mask common secret/PII shapes before text leaves the triage pipeline."""
    if not text:
        return ""
    redacted = str(text)
    for pattern, replacement in _REDACTIONS:
        redacted = pattern.sub(replacement, redacted)
    return redacted


def _to_vector(value: Any) -> Optional[List[float]]:
    if value is None:
        return None
    try:
        return [float(v) for v in value]
    except (TypeError, ValueError):
        return None


def _cosine_similarity(left: Optional[Sequence[float]], right: Optional[Sequence[float]]) -> float:
    if not left or not right:
        return 0.0
    length = min(len(left), len(right))
    dot = 0.0
    left_norm = 0.0
    right_norm = 0.0
    for idx in range(length):
        a = float(left[idx])
        b = float(right[idx])
        dot += a * b
        left_norm += a * a
        right_norm += b * b
    if left_norm <= 0.0 or right_norm <= 0.0:
        return 0.0
    return dot / (math.sqrt(left_norm) * math.sqrt(right_norm))


class DriftRadar:
    async def record_low_confidence_issue(
        self,
        db: AsyncSession,
        issue: Issue,
        confidence: float,
        embedding: Optional[Sequence[float]] = None,
        *,
        threshold: Optional[float] = None,
    ) -> DocsDriftCluster:
        """Record (or merge) a low-confidence / abstained issue as a Docs Drift cluster."""
        merge_threshold = (
            settings.DRIFT_CLUSTER_SIMILARITY_THRESHOLD if threshold is None else threshold
        )
        issue_embedding = embedding if embedding is not None else _to_vector(issue.embedding)
        confidence = float(confidence or 0.0)

        result = await db.execute(
            select(DocsDriftCluster).where(DocsDriftCluster.status == "open")
        )
        candidates = result.scalars().all()

        issue_id = str(issue.id)

        best_cluster: Optional[DocsDriftCluster] = None
        best_similarity = -1.0
        for cluster in candidates:
            similarity = _cosine_similarity(issue_embedding, _to_vector(cluster.centroid_embedding))
            if similarity > best_similarity:
                best_similarity = similarity
                best_cluster = cluster

        # An issue may only be a sample of a single open cluster: drop stale
        # memberships left behind by re-triage (e.g. same ticket re-ingested).
        for cluster in candidates:
            if best_cluster is not None and cluster.id == best_cluster.id:
                continue
            samples = list(cluster.sample_issue_ids or [])
            if issue_id in samples:
                samples = [sample for sample in samples if sample != issue_id]
                cluster.sample_issue_ids = samples
                cluster.issue_count = max(0, len(samples))
                cluster.updated_at = datetime.now(timezone.utc)
                if not samples:
                    await db.delete(cluster)
        await db.flush()
        if best_cluster is not None and best_similarity >= merge_threshold:
            cluster = best_cluster
            previous_count = int(cluster.issue_count or 0)
            new_count = previous_count + 1
            previous_avg = float(cluster.avg_confidence or 0.0)
            cluster.avg_confidence = round(
                (previous_avg * previous_count + confidence) / new_count, 4
            )
            cluster.issue_count = new_count
            samples = list(cluster.sample_issue_ids or [])
            if issue_id not in samples:
                samples.append(issue_id)
            cluster.sample_issue_ids = samples[-MAX_SAMPLE_ISSUES:]
            cluster.updated_at = datetime.now(timezone.utc)
            await db.flush()
            return cluster

        label = redact_text((issue.title or "Untitled issue").strip())[:240]
        summary_source = redact_text(issue.description or issue.title or "")
        topic_summary = (
            f"Recurring ungrounded issue: {label}. "
            f"Aggregated from low-confidence triage outcomes — documentation coverage is missing "
            f"for this topic. Representative report: {summary_source[:400]}"
        )
        cluster = DocsDriftCluster(
            cluster_label=label or "Untitled drift cluster",
            topic_summary=topic_summary,
            issue_count=1,
            avg_confidence=round(confidence, 4),
            sample_issue_ids=[issue_id],
            centroid_embedding=list(issue_embedding) if issue_embedding is not None else None,
            status="open",
        )
        db.add(cluster)
        await db.flush()
        return cluster

    async def remove_issue_from_clusters(self, db: AsyncSession, issue_id) -> None:
        """Drop an issue from open drift clusters once its triage is grounded again."""
        target = str(issue_id)
        result = await db.execute(
            select(DocsDriftCluster).where(DocsDriftCluster.status == "open")
        )
        for cluster in result.scalars().all():
            samples = list(cluster.sample_issue_ids or [])
            if target not in samples:
                continue
            samples = [sample for sample in samples if sample != target]
            cluster.sample_issue_ids = samples
            cluster.issue_count = max(0, len(samples))
            cluster.updated_at = datetime.now(timezone.utc)
            if not samples:
                await db.delete(cluster)
        await db.flush()

    async def build_doc_draft(self, db: AsyncSession, cluster: DocsDriftCluster) -> Dict[str, str]:
        """Synthesize a Markdown Academy/Docs draft from the cluster + resolved ticket thread notes."""
        title = cluster.generated_doc_title or f"Guide: {redact_text(cluster.cluster_label)}"

        sample_ids: List[str] = []
        for raw in cluster.sample_issue_ids or []:
            try:
                sample_ids.append(str(UUID(str(raw))))
            except (ValueError, AttributeError, TypeError):
                continue

        issues: List[Issue] = []
        notes_by_issue: List[IssueNote] = []
        if sample_ids:
            issue_res = await db.execute(
                select(Issue).where(Issue.id.in_([UUID(i) for i in sample_ids]))
            )
            issues = issue_res.scalars().all()
            if issues:
                note_res = await db.execute(
                    select(IssueNote)
                    .where(IssueNote.issue_id.in_([issue.id for issue in issues]))
                    .order_by(IssueNote.created_at.asc())
                )
                notes_by_issue = note_res.scalars().all()

        lines: List[str] = [f"# {title}", ""]
        lines.append("## Problem Summary")
        lines.append(redact_text(cluster.topic_summary))
        lines.append("")

        if issues:
            lines.append("## Affected Tickets")
            for issue in issues:
                lines.append(
                    f"- #{issue.iid} — {redact_text(issue.title)} "
                    f"(state: {issue.state}, reporter: @{issue.author_username})"
                )
            lines.append("")

        resolution_notes = [
            note
            for note in notes_by_issue
            if not note.is_bot and redact_text(note.body or "").strip()
        ]
        if resolution_notes:
            lines.append("## Resolution Context From Ticket Threads")
            for note in resolution_notes:
                excerpt = redact_text(note.body or "").strip()
                if len(excerpt) > 1200:
                    excerpt = excerpt[:1200].rstrip() + " …"
                lines.append(f"- @{note.author_username}: {excerpt}")
            lines.append("")

        lines.append("## Diagnostic & Resolution Checklist")
        lines.append("1. Confirm the failing component and current configuration state.")
        lines.append("2. Reproduce the reported error using read-only diagnostics.")
        lines.append("3. Apply the documented remediation and verify service recovery.")
        lines.append("")
        lines.append(
            "*Draft generated by the Docs Drift Radar from aggregated low-confidence triage outcomes; "
            "review before publishing to the Academy.*"
        )

        return {
            "title": title,
            "markdown_draft": "\n".join(lines).strip() + "\n",
        }


drift_radar = DriftRadar()
