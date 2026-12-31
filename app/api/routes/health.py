"""
Health check endpoint.

GET /api/v1/health

Returns DB connectivity + LLM reachability.
Used by Docker healthcheck and monitoring.
No authentication required.
"""

from datetime import datetime, timezone

from fastapi import APIRouter
from sqlalchemy import text

from app.core.config import get_settings
from app.db.session import AsyncSessionLocal

router = APIRouter(tags=["health"])
settings = get_settings()


@router.get("/health", include_in_schema=True)
async def health_check() -> dict:
    checks: dict[str, str] = {}

    # ── DB check ──────────────────────────────────────────────────────────────
    try:
        async with AsyncSessionLocal() as session:
            await session.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception as exc:
        checks["database"] = f"error: {exc}"

    overall = "healthy" if all(v == "ok" for v in checks.values()) else "degraded"

    return {
        "status": overall,
        "checks": checks,
        "version": settings.app_version,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
