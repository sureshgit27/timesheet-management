"""Versioned API: preserve Phase 1/2 probes and mount Phase 3 routers."""
from fastapi import APIRouter, Response, status
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import settings
from app.api.v1.endpoints import approvals, auth, clients, notifications, projects, reports, timesheets, users
from app.db.session import engine

api_router = APIRouter()


@api_router.get("/health", tags=["Health"])
def health_check() -> dict[str, str]:
    return {
        "status": "healthy",
        "application": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "environment": settings.APP_ENV,
    }


@api_router.get("/ready", tags=["Health"])
def readiness_check(response: Response) -> dict[str, str]:
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
            # A connection alone does not establish that migrations were run.
            revision = connection.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalars().first()
            if not revision:
                response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
                return {"status": "not ready", "database": "unmigrated"}
    except SQLAlchemyError:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "not ready", "database": "unavailable"}

    return {"status": "ready", "database": "connected"}


for module in (auth, users, clients, projects, timesheets, approvals, reports, notifications):
    api_router.include_router(module.router)
