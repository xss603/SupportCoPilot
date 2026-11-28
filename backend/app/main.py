import asyncio
from contextlib import asynccontextmanager, suppress

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.core.config import settings
from app.db.session import async_session_factory, init_db
from app.api.deps import AuthEnforcementMiddleware, require_reviewer
from app.api.endpoints.actions import router as actions_router
from app.api.endpoints.audit import router as audit_router
from app.api.endpoints.auth import router as auth_router
from app.api.endpoints.feedback import router as feedback_router
from app.api.endpoints.issues import router as issues_router
from app.api.endpoints.knowledge import router as knowledge_router
from app.api.endpoints.rules import router as rules_router
from app.api.endpoints.stats import router as stats_router
from app.api.endpoints.webhooks import router as webhook_router
from app.rag.crawler import docs_crawler


async def _sla_monitor_loop() -> None:
    """In-process SLA monitor (keeps the cockpit countdowns/alerts live without ARQ)."""
    from app.tasks.worker import check_sla_breaches_task

    while True:
        try:
            await check_sla_breaches_task({})
        except Exception as exc:  # pragma: no cover - defensive monitor
            print(f"Notice: SLA monitor cycle failed: {exc}")
        await asyncio.sleep(5.0)


@asynccontextmanager
async def lifespan(app: FastAPI):
    print("🚀 Initializing database schema and pgvector extension...")
    try:
        await init_db()
        print("✅ Database tables successfully created.")
    except Exception as e:
        print(f"Notice during DB init: {e}")

    try:
        from sqlalchemy import func, select
        from app.models.entities import DocChunk
        async with async_session_factory() as db:
            res = await db.execute(select(func.count(DocChunk.id)).where(DocChunk.source_type == "runbook"))
            runbook_count = res.scalar() or 0
            if runbook_count > 0:
                print(f"📚 {runbook_count} runbook chunks active in database (no local files needed).")
            else:
                count = await docs_crawler.index_local_runbooks(db, runbooks_dir="./runbooks")
                print(f"📚 Seeded {count} runbook chunks into database vector store.")
    except Exception as e:
        print(f"Notice during runbook check: {e}")

    sla_monitor = asyncio.create_task(_sla_monitor_loop())

    yield

    sla_monitor.cancel()
    with suppress(asyncio.CancelledError):
        await sla_monitor
    print("🛑 Shutting down GitLab Support Automation Platform...")


app = FastAPI(
    title=settings.PROJECT_NAME,
    description="Event-Driven GitLab Support Automation & Triage Platform with Hybrid RAG & Co-Pilot Workbench",
    version="1.0.0",
    lifespan=lifespan,
)

# Central RBAC gate (T5): authenticates every /api/v1 request except the public
# allowlist and enforces reviewer/admin role requirements (401/403).
app.add_middleware(AuthEnforcementMiddleware)

# CORS Middleware (no wildcard '*' with allow_credentials=True).
# Added after the auth middleware so it stays outermost and preflight OPTIONS
# requests are handled before RBAC.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount all 9 API Routers under /api/v1.
# Everything except /auth/login and the webhook requires at least reviewer; the
# admin-only mutations are additionally enforced by AuthEnforcementMiddleware.
_authenticated = [Depends(require_reviewer)]
app.include_router(auth_router, prefix=settings.API_V1_STR)
app.include_router(webhook_router, prefix=settings.API_V1_STR)
app.include_router(issues_router, prefix=settings.API_V1_STR, dependencies=_authenticated)
app.include_router(actions_router, prefix=settings.API_V1_STR, dependencies=_authenticated)
app.include_router(knowledge_router, prefix=settings.API_V1_STR, dependencies=_authenticated)
app.include_router(rules_router, prefix=settings.API_V1_STR, dependencies=_authenticated)
app.include_router(feedback_router, prefix=settings.API_V1_STR, dependencies=_authenticated)
app.include_router(audit_router, prefix=settings.API_V1_STR, dependencies=_authenticated)
app.include_router(stats_router, prefix=settings.API_V1_STR, dependencies=_authenticated)


@app.get("/healthz", tags=["Health"])
async def health_check():
    return {
        "status": "healthy",
        "service": settings.PROJECT_NAME,
        "mode": "Co-Pilot" if not settings.ENABLE_AUTO_EXECUTION else "Auto-Pilot",
        "model": settings.LLM_MODEL,
    }
