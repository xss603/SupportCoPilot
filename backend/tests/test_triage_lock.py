"""Unit tests for the per-issue triage lock and label-authoritative priority."""

import asyncio
from uuid import uuid4

import pytest

from app.services import triage_lock as triage_lock_module
from app.services.triage_lock import TriageLock
from app.services.triage_service import triage_service


def test_priority_from_labels_is_authoritative_and_case_insensitive() -> None:
    assert triage_service.priority_from_labels(["team::security", "severity::P1"]) == "P1"
    assert triage_service.priority_from_labels(["severity::p2"]) == "P2"
    assert triage_service.priority_from_labels(["severity::P9", "team::data"]) is None
    assert triage_service.priority_from_labels(None) is None


def test_suggested_labels_follow_effective_priority() -> None:
    labels = triage_service._apply_priority_to_labels(
        ["ai-triaged", "severity::P2"], "P1"
    )
    assert "severity::P1" in labels
    assert "severity::P2" not in labels
    # A model that omits the severity label still gets a coherent one.
    labels = triage_service._apply_priority_to_labels(["needs-human-review"], "P3")
    assert "severity::P3" in labels


def test_lock_guards_one_process_even_without_redis(monkeypatch: pytest.MonkeyPatch) -> None:
    """Redis unavailable must not disable mutual exclusion inside one process."""
    monkeypatch.setattr(triage_lock_module, "_make_redis_client", lambda: None)
    lock = TriageLock()
    issue_id = uuid4()

    async def scenario() -> None:
        first = await lock.acquire(issue_id)
        assert first is not None
        assert await lock.acquire(issue_id) is None  # duplicate concurrent task
        await lock.release(first)
        second = await lock.acquire(issue_id)
        assert second is not None
        await lock.release(second)

    asyncio.run(scenario())


def test_lock_degrades_when_redis_set_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    """A Redis connection error falls back to the in-process guard."""

    class BrokenClient:
        async def set(self, *args, **kwargs):
            raise ConnectionError("redis down")

        async def aclose(self) -> None:
            return None

    monkeypatch.setattr(triage_lock_module, "_make_redis_client", lambda: BrokenClient())
    lock = TriageLock()
    issue_id = uuid4()

    async def scenario() -> None:
        first = await lock.acquire(issue_id)
        assert first is not None
        assert first.redis_acquired is False
        assert await lock.acquire(issue_id) is None
        await lock.release(first)
        second = await lock.acquire(issue_id)
        assert second is not None
        await lock.release(second)

    asyncio.run(scenario())
