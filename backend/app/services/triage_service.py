import re
import time
from typing import Dict, Any, Optional, List, Sequence
from uuid import UUID
from datetime import datetime, timezone, timedelta
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_
from app.models.entities import Issue, TriageAssessment, ProposedAction, AuditLog
from app.rag.drift_radar import drift_radar
from app.rag.embeddings import embedding_service
from app.rag.hybrid_retriever import hybrid_retriever
from app.rag.runbook_generator import runbook_generator
from app.services.llm_client import llm_client
from app.services.duplicate_detector import duplicate_detector
from app.services.feedback_service import contains_sensitive_data, redact_text
from app.services.sla_service import compute_due_at, get_policy
from app.services.triage_lock import triage_lock
from app.gitlab.client import gitlab_manager
from app.core.config import settings


_URL_TOKEN_RE = re.compile(r"https?://[^\s)\]>\"'`]+")
_MD_LINK_RE = re.compile(r"\[([^\]]*)\]\(([^)\s]+)\)")

_SLA_MINUTES_BY_PRIORITY = {
    "P1": settings.SLA_P1_HOURS * 60,
    "P2": settings.SLA_P2_HOURS * 60,
    "P3": settings.SLA_P3_HOURS * 60,
    "P4": settings.SLA_P4_HOURS * 60,
}


def _strip_ungrounded_urls(markdown: str, valid_urls: Sequence[str]) -> str:
    """Remove/mask URLs that do not resolve to an indexed DocChunk citation.

    LLM output is untrusted: it may invent documentation URLs. Only URLs that
    were actually retrieved from the index may remain in the published draft.
    """
    if not markdown:
        return ""
    allowed = {url for url in valid_urls if url}

    def _link_repl(match: "re.Match[str]") -> str:
        label, url = match.group(1), match.group(2)
        return match.group(0) if url in allowed else label

    sanitized = _MD_LINK_RE.sub(_link_repl, markdown)

    def _url_repl(match: "re.Match[str]") -> str:
        raw = match.group(0)
        token = raw.rstrip(".,);:")
        return raw if token in allowed else "internal documentation"

    return _URL_TOKEN_RE.sub(_url_repl, sanitized)


class TriageService:
    _SEVERITY_LABEL_RE = re.compile(r"^severity::(p[1-4])$", re.IGNORECASE)

    def priority_from_labels(self, labels: Optional[Sequence[str]]) -> Optional[str]:
        """Return the priority declared by an explicit ``severity::PN`` label.

        A human-declared severity is authoritative over the model's guess; GitLab
        issues are routinely created with ``severity::P1`` for critical outages.
        """
        for label in labels or []:
            match = self._SEVERITY_LABEL_RE.match(str(label).strip())
            if match:
                return match.group(1).upper()
        return None

    @classmethod
    def _apply_priority_to_labels(
        cls, labels: Optional[Sequence[str]], priority: str
    ) -> List[str]:
        """Keep suggested labels coherent with the effective priority."""
        kept: List[str] = []
        replaced = False
        for label in labels or []:
            if cls._SEVERITY_LABEL_RE.match(str(label).strip()):
                kept.append(f"severity::{priority}")
                replaced = True
            else:
                kept.append(str(label))
        if not replaced:
            kept.append(f"severity::{priority}")
        return kept

    def sanitize_description(self, raw: str) -> str:
        """Redact typed secrets/PII, strip base64 images and truncate stack traces.

        T4 requires that no raw credential (GitLab PAT/OAuth/runner token, AWS key,
        PEM private key, JWT, Bearer token, credentialed DSN, generic secret) or
        PII email survives into ``sanitized_description``, the embedding input or
        any LLM prompt. Redaction runs before truncation so a mask is never cut.
        """
        if not raw:
            return ""
        import re
        # Typed redaction masks first (docs/THREAT_MODEL.md T4).
        text = redact_text(raw)
        # Remove markdown images
        text = re.sub(r"!\[.*?\]\(.*?\)", "[Image Removed]", text)
        # Truncate giant code fences to avoid context explosion
        def repl(match):
            m = match.group(0)
            if len(m) > 1000:
                return m[:1000] + "\n... [Stack trace truncated for LLM]"
            return m
        text = re.sub(r"```[\s\S]*?```", repl, text)
        return text[:3000].strip()

    async def triage_issue(
        self, db: AsyncSession, issue: Issue
    ) -> Optional[TriageAssessment]:
        """Run the triage pipeline once per issue, guarded by a per-issue lock.

        SPEC F08 / PROJECT.md feature 8: concurrent triage tasks for the same
        issue (API background task, ARQ worker, reconciliation poller) must not
        double-call the LLM. The non-blocking lock is acquired before any work;
        a duplicate concurrent task returns ``None`` instead of triaging.
        """
        handle = await triage_lock.acquire(issue.id)
        if handle is None:
            print(
                f"⏭️ [Triage Pipeline] Issue #{issue.iid} is already being triaged; "
                "skipping duplicate concurrent task."
            )
            return None
        try:
            return await self._triage_issue_unlocked(db, issue)
        finally:
            await triage_lock.release(handle)

    async def _triage_issue_unlocked(
        self, db: AsyncSession, issue: Issue
    ) -> TriageAssessment:
        """Executes the full end-to-end AI triage pipeline for a GitLab issue."""
        start_time = time.time()
        print(f"🚀 [Triage Pipeline] Starting analysis for Issue #{issue.iid} ({issue.title})")

        # 1. Sanitize text
        clean_desc = self.sanitize_description(issue.description or "")
        issue.sanitized_description = clean_desc
        # T4 auditability flag: true whenever any typed mask was applied.
        issue.redaction_applied = bool(
            contains_sensitive_data(issue.description or "")
            or "[REDACTED:" in clean_desc
        )

        # 2. Compute issue vector embedding
        full_text = f"{issue.title}\n{clean_desc[:500]}"
        issue_embedding = await embedding_service.get_embedding(full_text)
        issue.embedding = issue_embedding
        await db.commit()

        # 3. Detect duplicate candidates
        duplicates = await duplicate_detector.find_duplicates(db, issue)
        dup_summary = ""
        if duplicates:
            dup_summary = "\n".join(
                [f"- #{d['candidate_iid']}: {d['candidate_title']} ({int(d['similarity_score']*100)}% match)" for d in duplicates]
            )

        # 4. Hybrid RAG retrieval from Documentation and Academy
        query = f"{issue.title} {clean_desc[:200]}"
        doc_citations = await hybrid_retriever.retrieve(db, query=query, top_k=4)
        rag_max_score = max(
            (float(doc.get("similarity_score") or 0.0) for doc in (doc_citations or [])),
            default=0.0,
        )
        rag_abstained = rag_max_score < settings.RAG_MIN_CONFIDENCE

        # 5. Invoke LLM for structured classification and technical draft
        llm_output = await llm_client.generate_triage(
            title=issue.title,
            description=clean_desc,
            author=issue.author_username,
            labels=issue.labels,
            doc_citations=doc_citations,
            duplicate_info=dup_summary
        )

        # A human-declared severity label on the GitLab issue is authoritative:
        # it must drive the persisted priority (and therefore the SLA policy)
        # even when the model's guess disagrees.
        label_priority = self.priority_from_labels(issue.labels)
        effective_priority = label_priority or llm_output.priority
        if label_priority and label_priority != llm_output.priority:
            print(
                f"🏷️ [Triage Pipeline] Explicit severity::{label_priority} label overrides "
                f"LLM priority {llm_output.priority} for Issue #{issue.iid}"
            )
        suggested_labels = self._apply_priority_to_labels(
            llm_output.suggested_labels, effective_priority
        )

        # 6. Determine Human Approval vs. Auto-Pilot.
        # Abstain when either the retrieval grounding or the model certainty is
        # below the RAG confidence floor; abstained triages always need a human.
        abstained = bool(rag_abstained or llm_output.confidence < settings.RAG_MIN_CONFIDENCE)
        is_high_confidence = llm_output.confidence >= settings.AUTO_PILOT_CONFIDENCE_THRESHOLD
        requires_human = abstained or not (is_high_confidence and settings.ENABLE_AUTO_EXECUTION)

        approval_status = "pending"
        if not requires_human:
            approval_status = "auto_executed"

        # 7. Create Triage Assessment Record
        # Persist citations in the public `CitedDocItem` shape
        # ({title, url, section, excerpt, score}) so GET /issues/{id} always
        # validates. The retriever returns internal keys (source_url,
        # section_header, content, similarity_score) that are still passed
        # verbatim to the LLM prompt above.
        valid_urls = {
            str(doc.get("source_url") or "")
            for doc in (doc_citations or [])
            if isinstance(doc, dict) and doc.get("source_url")
        }
        persisted_citations = [] if abstained else [
            {
                "title": str(doc.get("title") or "Documentation"),
                "url": str(doc.get("source_url") or doc.get("url") or ""),
                "section": doc.get("section_header") or doc.get("section"),
                "excerpt": (doc.get("content") or doc.get("excerpt") or "")[:600],
                "score": float(
                    doc.get("similarity_score", doc.get("score", 0.0)) or 0.0
                ),
            }
            for doc in (doc_citations or [])
            if isinstance(doc, dict) and str(doc.get("source_url") or "") in valid_urls
        ]
        # Cite each document at most once: a page can yield several chunks and
        # the retriever already keeps its highest-scoring one first.
        _seen_citation_urls = set()
        _deduped_citations = []
        for _citation in persisted_citations:
            _url = (_citation.get("url") or "").strip()
            if _url and _url in _seen_citation_urls:
                continue
            if _url:
                _seen_citation_urls.add(_url)
            _deduped_citations.append(_citation)
        persisted_citations = _deduped_citations

        grounded_draft = _strip_ungrounded_urls(llm_output.draft_reply_markdown, list(valid_urls))
        grounded_root_cause = _strip_ungrounded_urls(
            llm_output.root_cause_analysis or "", list(valid_urls)
        )
        grounded_summary = _strip_ungrounded_urls(llm_output.summary or "", list(valid_urls))
        diagnostic_runbook = runbook_generator.generate(
            issue,
            component=llm_output.component,
            category=llm_output.category,
            abstained=abstained,
        )

        persisted_confidence = round(llm_output.confidence, 2)
        if abstained:
            persisted_confidence = min(persisted_confidence, 0.64)

        assessment = TriageAssessment(
            issue_id=issue.id,
            category=llm_output.category,
            priority=effective_priority,
            component=llm_output.component,
            confidence=persisted_confidence,
            rag_max_score=round(float(rag_max_score), 4),
            abstained=bool(abstained),
            redaction_applied=bool(issue.redaction_applied),
            summary=grounded_summary,
            root_cause_analysis=grounded_root_cause,
            draft_reply_markdown=grounded_draft,
            suggested_labels=suggested_labels,
            cited_docs=persisted_citations,
            diagnostic_runbook=diagnostic_runbook,
            requires_human_approval=requires_human,
            approval_status=approval_status,
        )
        db.add(assessment)
        await db.flush()

        # Docs Drift Radar: abstained / low-confidence outcomes signal missing docs;
        # a grounded outcome clears any stale drift membership for this issue.
        if abstained or assessment.confidence < settings.RAG_MIN_CONFIDENCE:
            await drift_radar.record_low_confidence_issue(
                db,
                issue,
                confidence=float(assessment.confidence or 0.0),
                embedding=issue_embedding,
            )
        else:
            await drift_radar.remove_issue_from_clusters(db, issue.id)

        # 8. Create Proposed Actions
        # Action A: Add labels
        action_labels = ProposedAction(
            triage_id=assessment.id,
            action_type="add_labels",
            payload={"labels": suggested_labels + ["ai-triaged"]},
            is_destructive=False,
            status="EXECUTED" if not requires_human else "DRAFT"
        )
        db.add(action_labels)

        # Action B: Post response note
        action_comment = ProposedAction(
            triage_id=assessment.id,
            action_type="comment",
            payload={"note_body": llm_output.draft_reply_markdown},
            is_destructive=False,
            status="EXECUTED" if not requires_human else "DRAFT"
        )
        db.add(action_comment)

        # Action C: Downstream ticket if required
        if llm_output.requires_downstream_ticket:
            spec = llm_output.downstream_ticket_spec or {}
            action_escalate = ProposedAction(
                triage_id=assessment.id,
                action_type="escalate_downstream",
                payload={
                    "target_project_id": spec.get("target_project_id", issue.project_id),
                    "title": f"[Escalation] {issue.title}",
                    "description": spec.get("description", llm_output.root_cause_analysis),
                    "labels": ["escalated", "team::platform"]
                },
                is_destructive=True, # Mutating/escalation action always requires approval unless forced
                status="DRAFT"
            )
            db.add(action_escalate)

        # Update issue status
        if abstained:
            issue.status = "human_review"
        elif not requires_human:
            issue.status = "auto_resolved"
        else:
            issue.status = "pending_approval"
        issue.triaged_at = datetime.now(timezone.utc)
        issue.priority = effective_priority
        if not issue.sla_due_at:
            sla_policy = await get_policy(db, effective_priority)
            issue.sla_due_at = compute_due_at(issue.triaged_at, sla_policy)
            issue.sla_status = "ok"

        # 9. If auto-pilot, execute immediately
        if not requires_human:
            try:
                gitlab_manager.update_labels(issue.project_id, issue.iid, suggested_labels + ["ai-triaged"])
                gitlab_manager.add_comment(issue.project_id, issue.iid, llm_output.draft_reply_markdown)
                action_labels.executed_at = datetime.now(timezone.utc)
                action_comment.executed_at = datetime.now(timezone.utc)
            except Exception as e:
                print(f"Failed auto-execution: {e}")

        # 10. Audit Log
        duration_ms = int((time.time() - start_time) * 1000)
        assessment.latency_ms = duration_ms
        audit = AuditLog(
            entity_type="triage",
            entity_id=str(assessment.id),
            actor="ai:gemini",
            event="triage_generated",
            details={
                "issue_iid": issue.iid,
                "project_id": issue.project_id,
                "confidence": llm_output.confidence,
                "priority": effective_priority,
                "label_priority_override": (
                    label_priority if label_priority != llm_output.priority else None
                ),
                "requires_approval": requires_human,
                "duration_ms": duration_ms
            }
        )
        db.add(audit)
        await db.commit()

        print(f"✅ [Triage Pipeline] Completed Issue #{issue.iid} in {duration_ms}ms (Status: {issue.status})")
        return assessment

    @staticmethod
    def filter_actions_by_ids(actions, action_ids):
        """Keep only the explicitly approved actions (all actions when None)."""
        if action_ids is None:
            return list(actions)
        allowed = {str(action_id) for action_id in action_ids}
        return [action for action in actions if str(action.id) in allowed]

    async def execute_approved_actions(
        self,
        db: AsyncSession,
        triage_id: UUID,
        actor: str = "user:engineer",
        edited_reply: Optional[str] = None,
        custom_labels: Optional[List[str]] = None,
        action_ids: Optional[List[UUID]] = None,
    ) -> List[Dict[str, Any]]:
        """
        Executes human-approved actions (comment, labels, escalations) and logs to audit trail.
        """
        stmt = (
            select(TriageAssessment)
            .where(TriageAssessment.id == triage_id)
        )
        res = await db.execute(stmt)
        assessment = res.scalar_one_or_none()
        if not assessment:
            raise ValueError("Triage assessment not found")

        # Load issue
        stmt_issue = select(Issue).where(Issue.id == assessment.issue_id)
        res_issue = await db.execute(stmt_issue)
        issue = res_issue.scalar_one()

        # Load actions
        stmt_actions = select(ProposedAction).where(ProposedAction.triage_id == triage_id)
        res_actions = await db.execute(stmt_actions)
        actions = res_actions.scalars().all()

        # Approval is per-action: when the reviewer ticks a subset in the
        # workbench we must never execute the rest (e.g. cross-repo clones).
        actions = self.filter_actions_by_ids(actions, action_ids)

        results = []
        for action in actions:
            if action.status == "EXECUTED":
                continue

            try:
                if action.action_type == "comment":
                    body = edited_reply or action.payload.get("note_body", "")
                    comment_res = gitlab_manager.add_comment(issue.project_id, issue.iid, body)
                    action.status = "EXECUTED"
                    action.execution_result = comment_res
                    action.executed_at = datetime.now(timezone.utc)
                    results.append({"action_id": str(action.id), "type": "comment", "status": "EXECUTED"})

                elif action.action_type == "add_labels":
                    labels = custom_labels or action.payload.get("labels", [])
                    final_labels = list(set(labels + ["ai-triaged"]))
                    label_res = gitlab_manager.update_labels(issue.project_id, issue.iid, final_labels)
                    action.status = "EXECUTED"
                    action.execution_result = {"labels": label_res}
                    action.executed_at = datetime.now(timezone.utc)
                    results.append({"action_id": str(action.id), "type": "add_labels", "status": "EXECUTED"})

                elif action.action_type == "escalate_downstream":
                    p = action.payload
                    clone_res = gitlab_manager.clone_or_escalate_issue(
                        source_project_id=issue.project_id,
                        source_issue_iid=issue.iid,
                        target_project_id=p.get("target_project_id", issue.project_id),
                        title=p.get("title", f"[Escalated] {issue.title}"),
                        description=p.get("description", ""),
                        labels=p.get("labels", ["escalated"])
                    )
                    action.status = "EXECUTED"
                    action.execution_result = clone_res
                    action.executed_at = datetime.now(timezone.utc)
                    results.append({"action_id": str(action.id), "type": "escalate_downstream", "status": "EXECUTED"})

            except Exception as e:
                action.status = "FAILED"
                action.execution_error = str(e)
                results.append({"action_id": str(action.id), "type": action.action_type, "status": "FAILED", "error": str(e)})

        assessment.approval_status = "approved"
        assessment.approved_by = actor
        assessment.approved_at = datetime.now(timezone.utc)
        issue.status = "triaged"

        # Audit Log
        audit = AuditLog(
            entity_type="action",
            entity_id=str(assessment.id),
            actor=actor,
            event="action_approved_and_executed",
            details={"results": results}
        )
        db.add(audit)
        await db.commit()

        return results


triage_service = TriageService()
