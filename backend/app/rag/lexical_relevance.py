"""Lexical-relevance helpers shared by retrieval and prompt construction.

Embedding-only retrieval can surface a document that is semantically close in
the vector index yet shares no vocabulary with the reported issue (for example a
generic landing/index page that happens to embed near an unrelated topic).  Such
a hit is not grounding evidence: it must not lift the RAG confidence above the
abstention floor, and its body must not be injected into the triage prompt as
"documentation context".  Both call sites therefore use the same conservative
"shares a significant token" test.
"""

from __future__ import annotations

import re
from typing import Optional, Set

# Tokens shorter than this are not considered evidence of topical relevance.
MIN_SIGNIFICANT_TOKEN_LEN = 4

# Generic English / incident vocabulary.  A shared word like "error" or "sync"
# does not mean a documentation chunk is actually about the reported issue, so
# these are excluded from lexical-relevance tests.
GENERIC_TOKENS: Set[str] = {
    "about", "after", "again", "against", "also", "been", "before", "being",
    "below", "between", "cannot", "check", "checks", "could", "docs", "does",
    "during", "each", "error", "errors", "event", "events", "fail", "failed",
    "failing", "failure", "failures", "false", "from", "have", "here", "html",
    "http", "https", "into", "issue", "issues", "just", "like", "main", "make",
    "many", "more", "most", "must", "need", "needs", "none", "null", "only",
    "other", "over", "please", "section", "service", "services", "should",
    "some", "such", "support", "sync", "system", "test", "tests", "than",
    "that", "their", "them", "then", "there", "these", "they", "this", "those",
    "through", "timeout", "timeouts", "title", "true", "under", "used", "user",
    "users", "using", "very", "was", "webhook", "webhooks", "were", "what",
    "when", "where", "which", "while", "will", "with", "would", "your",
}

_TOKEN_RE = re.compile(r"[a-zA-Z0-9]+")


def significant_tokens(text: Optional[str]) -> Set[str]:
    """Return lowercase significant tokens (len > 3, excluding generic words)."""
    if not text:
        return set()
    return {
        token
        for token in (match.lower() for match in _TOKEN_RE.findall(str(text)))
        if len(token) >= MIN_SIGNIFICANT_TOKEN_LEN and token not in GENERIC_TOKENS
    }


def shares_significant_token(text: Optional[str], query_tokens: Set[str]) -> bool:
    """True when *text* shares at least one non-generic token with the query."""
    if not query_tokens or not text:
        return False
    return bool(significant_tokens(text) & query_tokens)


__all__ = [
    "GENERIC_TOKENS",
    "MIN_SIGNIFICANT_TOKEN_LEN",
    "shares_significant_token",
    "significant_tokens",
]
