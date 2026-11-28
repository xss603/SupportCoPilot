"""RAG grounding, abstention, Docs Drift, and Auto-Runbook safety evaluation package."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from tests.eval.run_eval import (
        DEFAULT_ABSTENTION_THRESHOLD,
        EvalCaseResult,
        EvalMetrics,
        EvalReport,
        compute_metrics,
        cosine_similarity,
        evaluate_live,
        evaluate_offline,
        evaluate_single_case,
        extract_bash_commands,
        extract_urls,
        load_dataset,
        main,
        validate_readonly_command,
    )

__all__ = [
    "DEFAULT_ABSTENTION_THRESHOLD",
    "EvalCaseResult",
    "EvalMetrics",
    "EvalReport",
    "compute_metrics",
    "cosine_similarity",
    "evaluate_live",
    "evaluate_offline",
    "evaluate_single_case",
    "extract_bash_commands",
    "extract_urls",
    "load_dataset",
    "main",
    "validate_readonly_command",
]


def __getattr__(name: str) -> Any:
    """Lazy re-export to avoid pre-importing run_eval during `python -m tests.eval.run_eval`."""
    if name in __all__:
        from tests.eval import run_eval

        return getattr(run_eval, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
