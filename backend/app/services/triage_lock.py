"""Per-issue distributed triage lock (Redis ``SET NX EX`` + in-process guard).

PROJECT.md feature 8 / SPEC F08 require that two concurrent triage tasks for the
same issue never both call the LLM. The lock is intentionally fail-safe:

* ``SET key token NX EX <ttl>`` makes the acquisition atomic across processes
  (API background task, ARQ worker, reconciliation poller).
* Release uses a compare-and-delete Lua script so a task only ever releases its
  own lock (never one re-acquired by another task after TTL expiry).
* An ``asyncio.Lock`` per issue always guards the single-process case first, so
  the pipeline stays correct when Redis is unreachable. Redis failures degrade
  to that local guard instead of failing triage.
* Redis outages are retried after a short cooldown, and each lock handle owns
  its own short-lived connection so no state is shared across event loops.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any, Dict, Optional
from uuid import uuid4

from app.core.config import settings

# Triage (embedding + RAG + LLM + persistence) should stay well below this.
LOCK_TTL_SECONDS = 180
# Do not block every triage on a dead Redis; retry after this cooldown.
_REDIS_RETRY_COOLDOWN_SECONDS = 30.0

# Compare-and-delete: only the owner token may release the key.
_RELEASE_SCRIPT = """
if redis.call('get', KEYS[1]) == ARGV[1] then
    return redis.call('del', KEYS[1])
end
return 0
"""

_local_locks: Dict[str, asyncio.Lock] = {}
_redis_retry_at: float = 0.0
_redis_warned = False


@dataclass
class TriageLockHandle:
    """Acquired lock: owns the local mutex and (optionally) the Redis connection."""

    key: str
    token: str
    local: asyncio.Lock
    client: Optional[Any] = None
    redis_acquired: bool = False
    extra: Dict[str, Any] = field(default_factory=dict)


def redis_lock_key(issue_id: Any) -> str:
    return f"gsc:triage:lock:{issue_id}"


def _make_redis_client() -> Optional[Any]:
    """Return a fresh, lazily-connecting Redis client or None when unavailable."""
    global _redis_retry_at
    if time.monotonic() < _redis_retry_at:
        return None
    try:
        from redis.asyncio import Redis
    except Exception:  # redis package missing -> local guard only
        _redis_retry_at = time.monotonic() + _REDIS_RETRY_COOLDOWN_SECONDS
        return None
    dsn = settings.REDIS_URL or ""
    if not dsn:
        return None
    try:
        return Redis.from_url(
            dsn,
            socket_connect_timeout=0.75,
            socket_timeout=0.75,
            health_check_interval=0,
            decode_responses=True,
        )
    except Exception:
        _redis_retry_at = time.monotonic() + _REDIS_RETRY_COOLDOWN_SECONDS
        return None


def _note_redis_failure(exc: BaseException) -> None:
    """Back off from Redis after a failure and log the degradation once."""
    global _redis_retry_at, _redis_warned
    _redis_retry_at = time.monotonic() + _REDIS_RETRY_COOLDOWN_SECONDS
    if not _redis_warned:
        _redis_warned = True
        print(
            "Notice: Redis unavailable for triage locking "
            f"({type(exc).__name__}: {exc}); using in-process lock only."
        )


class TriageLock:
    """Non-blocking per-issue lock with graceful Redis degradation."""

    async def acquire(self, issue_id: Any) -> Optional[TriageLockHandle]:
        """Try to take the lock. Returns None when another task holds it."""
        key = redis_lock_key(issue_id)
        local = _local_locks.setdefault(key, asyncio.Lock())
        # asyncio.Lock.acquire() returns without yielding on the uncontended
        # path, so the locked() check + acquire is atomic within one loop.
        if local.locked():
            return None
        await local.acquire()
        handle = TriageLockHandle(key=key, token=uuid4().hex, local=local)

        client = _make_redis_client()
        if client is None:
            return handle

        try:
            acquired = await client.set(
                key, handle.token, nx=True, ex=LOCK_TTL_SECONDS
            )
        except Exception as exc:  # connection refused / timeout / bad DSN
            _note_redis_failure(exc)
            try:
                await client.aclose()
            except Exception:
                pass
            return handle

        if acquired:
            handle.client = client
            handle.redis_acquired = True
            return handle

        # Another process holds the issue lock: back off completely.
        try:
            await client.aclose()
        except Exception:
            pass
        self._release_local(handle)
        return None

    async def release(self, handle: Optional[TriageLockHandle]) -> None:
        if handle is None:
            return
        if handle.client is not None and handle.redis_acquired:
            try:
                await handle.client.eval(_RELEASE_SCRIPT, 1, handle.key, handle.token)
            except Exception:
                pass
            finally:
                try:
                    await handle.client.aclose()
                except Exception:
                    pass
        self._release_local(handle)

    @staticmethod
    def _release_local(handle: TriageLockHandle) -> None:
        try:
            handle.local.release()
        except RuntimeError:
            return
        # Drop the per-issue mutex once nobody holds or waits on it so the
        # registry does not grow with every issue ever triaged.
        if not handle.local.locked():
            existing = _local_locks.get(handle.key)
            if existing is handle.local:
                _local_locks.pop(handle.key, None)


triage_lock = TriageLock()
