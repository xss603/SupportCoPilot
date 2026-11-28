from typing import List, Dict, Any, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, or_, func, text
from app.core.config import settings
from app.models.entities import DocChunk
from app.rag.embeddings import embedding_service
from app.rag.lexical_relevance import shares_significant_token, significant_tokens


class HybridRetriever:
    async def retrieve(
        self,
        db: AsyncSession,
        query: str,
        top_k: int = 5,
        source_type: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """
        Executes hybrid retrieval combining pgvector cosine distance and keyword matching.
        Returns ranked chunks with citation URLs, section headers, and scores.
        """
        query_vector = await embedding_service.get_embedding(query)

        # 1. Semantic Vector Search Query using pgvector cosine distance (<=>).
        # pgvector's cosine distance is already ``1 - cosine_similarity`` (range 0..2),
        # so the similarity score is simply ``1 - distance`` clamped to [0, 1].
        distance_expr = DocChunk.embedding.cosine_distance(query_vector)

        stmt = select(
            DocChunk.id,
            DocChunk.title,
            DocChunk.source_url,
            DocChunk.section_header,
            DocChunk.content,
            DocChunk.source_type,
            distance_expr.label("distance")
        )

        if source_type:
            stmt = stmt.where(DocChunk.source_type == source_type)

        # Extract tokens for keyword boosting
        tokens = [t.lower() for t in query.split() if len(t) > 3][:6]
        if tokens:
            keyword_conditions = [DocChunk.content.ilike(f"%{tok}%") for tok in tokens]
            stmt = stmt.order_by(distance_expr).limit(top_k * 2)
        else:
            stmt = stmt.order_by(distance_expr).limit(top_k)

        result = await db.execute(stmt)
        rows = result.all()

        # Grounding gate: an embedding-only hit that shares no meaningful term
        # with the query (e.g. a generic docs landing/index page) is not
        # evidence that the corpus answers this issue.  Its score is capped
        # below the abstention floor so it can never satisfy RAG grounding.
        query_tokens = significant_tokens(query)
        ungrounded_score_cap = round(settings.RAG_MIN_CONFIDENCE * 0.5, 3)

        formatted_results = []
        for row in rows:
            dist = float(row.distance) if row.distance is not None else 1.0
            semantic_score = max(0.0, min(1.0, 1.0 - dist))

            # Calculate lexical / keyword match score (BM25-style token coverage)
            doc_text = f"{row.title or ''}\n{row.section_header or ''}\n{row.content or ''}"
            content_lower = doc_text.lower()
            keyword_hits = sum(1 for tok in tokens if tok in content_lower)
            keyword_boost = min(0.2, keyword_hits * 0.05)
            doc_tokens = significant_tokens(doc_text)
            lexical_overlap = (
                len(query_tokens & doc_tokens) / max(1, len(query_tokens))
                if query_tokens
                else 0.0
            )
            base_score = max(semantic_score, lexical_overlap * 0.85)
            final_score = min(1.0, round(base_score + keyword_boost, 3))
            if not shares_significant_token(doc_text, query_tokens):
                final_score = min(final_score, ungrounded_score_cap)

            formatted_results.append({
                "id": str(row.id),
                "title": row.title,
                "source_url": row.source_url,
                "section_header": row.section_header,
                "content": row.content,
                "source_type": row.source_type,
                "similarity_score": final_score
            })

        # Sort by final hybrid score
        formatted_results.sort(key=lambda x: x["similarity_score"], reverse=True)

        # A single document can contribute several chunks; citation lists should
        # name each document once (highest-scoring chunk wins).
        deduped: List[Dict[str, Any]] = []
        seen_urls = set()
        for item in formatted_results:
            url = (item.get("source_url") or "").strip()
            if url and url in seen_urls:
                continue
            if url:
                seen_urls.add(url)
            deduped.append(item)
        return deduped[:top_k]


hybrid_retriever = HybridRetriever()
