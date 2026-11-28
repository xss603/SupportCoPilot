from typing import List, Dict, Any, Optional
from uuid import UUID
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_, delete
from sqlalchemy.dialects.postgresql import insert as pg_insert
from app.models.entities import Issue, DuplicateCandidate
from app.core.config import settings


class DuplicateDetector:
    async def find_duplicates(
        self,
        db: AsyncSession,
        current_issue: Issue,
        threshold: float = settings.DUPLICATE_SIMILARITY_THRESHOLD,
        top_k: int = 4
    ) -> List[Dict[str, Any]]:
        """
        Calculates cosine distance against existing issues to detect duplicate or related tickets.

        The candidate set for this issue is *replaced* rather than appended to, so
        re-triage / note hooks stay idempotent under the ``uq_duplicate_pair``
        unique constraint (one row per ``(issue_id, candidate_issue_id)``).
        The insert itself is ``ON CONFLICT DO NOTHING`` so two concurrent triage
        runs for the same issue cannot raise ``UniqueViolationError`` either.

        ``similarity_score`` is the true cosine similarity of the stored issue
        embeddings (pgvector ``<=>`` returns cosine *distance*, so
        ``similarity = 1 - distance``), not a rescaled distance.
        """
        if current_issue.embedding is None:
            return []

        # Idempotent replacement of the issue's candidate set in the current
        # transaction: drop previous detections before persisting the new ones.
        await db.execute(
            delete(DuplicateCandidate).where(
                DuplicateCandidate.issue_id == current_issue.id
            )
        )

        # Vector distance expression
        distance_expr = Issue.embedding.cosine_distance(current_issue.embedding)

        stmt = (
            select(
                Issue.id,
                Issue.project_id,
                Issue.iid,
                Issue.title,
                Issue.state,
                Issue.web_url,
                distance_expr.label("distance")
            )
            .where(
                and_(
                    Issue.id != current_issue.id,
                    Issue.embedding.isnot(None)
                )
            )
            .order_by(distance_expr)
            .limit(top_k)
        )

        res = await db.execute(stmt)
        rows = res.all()

        duplicates: List[Dict[str, Any]] = []
        rows_to_insert: List[Dict[str, Any]] = []
        for r in rows:
            dist = float(r.distance) if r.distance is not None else 2.0
            similarity = max(0.0, min(1.0, 1.0 - dist))
            # Compare/store the metric at the same precision returned to clients
            # so the 0.82 threshold is deterministic at the boundary (0.819 vs
            # 0.820) despite float4 storage rounding in pgvector.
            score = round(similarity, 3)

            if score >= threshold:
                rows_to_insert.append(
                    {
                        "issue_id": current_issue.id,
                        "candidate_issue_id": r.id,
                        "similarity_score": score,
                        "comparison_notes": (
                            f"Detected {round(score * 100, 1)}% semantic similarity "
                            f"with #{r.iid} ({r.title})"
                        ),
                    }
                )
                duplicates.append({
                    "candidate_issue_id": r.id,
                    "candidate_iid": r.iid,
                    "candidate_title": r.title,
                    "candidate_web_url": r.web_url,
                    "similarity_score": score,
                    "comparison_notes": f"High semantic overlap ({round(score * 100, 1)}%)"
                })

        if rows_to_insert:
            insert_stmt = pg_insert(DuplicateCandidate).values(rows_to_insert)
            await db.execute(
                insert_stmt.on_conflict_do_nothing(
                    index_elements=["issue_id", "candidate_issue_id"]
                )
            )

        # Commit unconditionally so a re-triage that now yields no candidates
        # also clears the stale rows (replacement semantics).
        await db.commit()

        return duplicates


duplicate_detector = DuplicateDetector()
