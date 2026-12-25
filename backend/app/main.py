from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.core.config import settings


def create_app() -> FastAPI:
    application = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        debug=settings.DEBUG,
        docs_url=(
            "/docs"
            if settings.APP_ENV != "production"
            else None
        ),
        redoc_url=(
            "/redoc"
            if settings.APP_ENV != "production"
            else None
        ),
        openapi_url=(
            "/openapi.json"
            if settings.APP_ENV != "production"
            else None
        ),
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=[
            "GET", "POST", "PUT",
            "PATCH", "DELETE", "OPTIONS"
        ],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-CSRF-Token",
        ],
    )

    application.include_router(
        api_router,
        prefix=settings.API_V1_PREFIX,
    )

    @application.get("/", tags=["System"])
    def root() -> dict[str, str]:
        return {
            "message": "Timesheet Management API",
            "version": settings.APP_VERSION,
        }

    return application


app = create_app()
