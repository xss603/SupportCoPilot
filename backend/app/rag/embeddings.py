from typing import List
import httpx
from app.core.config import settings


class EmbeddingService:
    def __init__(self):
        # Embeddings may be served by a different provider than the chat model
        # (e.g. a local static-embedding server).  Fall back to the LLM
        # provider when EMBEDDING_* is not configured.
        self.api_key = (
            settings.EMBEDDING_API_KEY or settings.LLM_API_KEY
        )
        self.base_url = (
            settings.EMBEDDING_BASE_URL or settings.LLM_BASE_URL
        ).rstrip("/")
        self.model = settings.EMBEDDING_MODEL

    async def get_embedding(self, text: str) -> List[float]:
        """Generate embedding vector for a single string"""
        embeddings = await self.get_embeddings_batch([text])
        return embeddings[0]

    async def get_embeddings_batch(self, texts: List[str]) -> List[List[float]]:
        """Generate embeddings for a batch of strings using OpenAI-compatible / Gemini endpoint"""
        clean_texts = [t.replace("\n", " ").strip()[:8000] for t in texts]
        
        # If no texts, return empty
        if not clean_texts:
            return []

        # Try calling the configured embeddings endpoint
        try:
            url = f"{self.base_url}/embeddings"
            async with httpx.AsyncClient(timeout=30.0) as client:
                res = await client.post(
                    url,
                    headers={
                        "Authorization": f"Bearer {self.api_key}",
                        "Content-Type": "application/json"
                    },
                    json={
                        "model": self.model,
                        "input": clean_texts
                    }
                )
                if res.status_code == 200:
                    data = res.json()
                    # Sort by index if returned out of order
                    items = sorted(data.get("data", []), key=lambda x: x.get("index", 0))
                    return [item["embedding"] for item in items]
        except Exception as e:
            print(f"Warning: Remote embedding call failed ({e}). Generating normalized pseudo-deterministic embedding vector.")

        # Resilient fallback: Generate normalized vector based on deterministic hashing
        # This allows offline development and testing without live API keys
        return [self._generate_fallback_embedding(t) for t in clean_texts]

    def _generate_fallback_embedding(self, text: str) -> List[float]:
        import hashlib
        import math
        import re

        dim = settings.EMBEDDING_DIMENSIONS
        vec = [0.0] * dim
        tokens = re.findall(r"[a-z0-9]{2,}", (text or "").lower())
        if not tokens:
            tokens = ["empty"]

        for tok in tokens:
            digest = hashlib.sha256(tok.encode("utf-8")).digest()
            idx = int.from_bytes(digest[:4], "little") % dim
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            vec[idx] += sign

        # Normalize L2
        norm = math.sqrt(sum(x * x for x in vec)) or 1.0
        return [x / norm for x in vec]


embedding_service = EmbeddingService()
