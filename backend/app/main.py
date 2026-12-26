from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.core.config import settings
from app.core.security_policy import validate_production
from app.core.recovery_policy import validate_recovery
from app.core.notification_policy import validate_notifications
from app.core.exceptions import install_exception_handlers


def create_app() -> FastAPI:
    public_host = validate_production()
    validate_recovery()
    validate_notifications()
    production = settings.APP_ENV == "production"
    application = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        debug=settings.DEBUG if settings.APP_ENV != "production" else False,
        docs_url="/docs" if settings.APP_ENV != "production" else None,
        redoc_url="/redoc" if settings.APP_ENV != "production" else None,
        openapi_url="/openapi.json" if settings.APP_ENV != "production" else None,
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-CSRF-Token"],
        expose_headers=["Retry-After"],
    )
    if public_host:
        application.add_middleware(TrustedHostMiddleware, allowed_hosts=[public_host], www_redirect=False)

    @application.middleware("http")
    async def security_headers(request: Request, call_next):
        # The ASGI server must accept forwarded scheme only from a trusted
        # ingress. Do not manually trust arbitrary X-Forwarded-Proto here.
        if production and request.url.scheme != "https":
            response = JSONResponse(status_code=400, content={"detail": "HTTPS required"})
        else:
            response = await call_next(request)
        if request.url.path.startswith(settings.API_V1_PREFIX + "/") or production:
            response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if production:
            response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"
            if request.url.scheme == "https":
                response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response

    install_exception_handlers(application)
    application.include_router(api_router, prefix=settings.API_V1_PREFIX)

    @application.get("/", tags=["System"])
    def root() -> dict[str, str]:
        return {"message": "Timesheet Management API", "version": settings.APP_VERSION}

    return application


app = create_app()
