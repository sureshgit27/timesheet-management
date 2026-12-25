import secrets
from typing import Annotated
from fastapi import APIRouter, Header, HTTPException, Request, Response

from app.api.dependencies import CurrentUser, Db, unauthorized
from app.core.config import settings
from app.schemas.user import LoginRequest, RegisterRequest, TokenResponse, UserOut
from app.services import auth as service

router = APIRouter(prefix="/auth", tags=["Authentication"])
REFRESH_NAME = "timesheet_refresh"
CSRF_NAME = "timesheet_csrf"
REFRESH_PATH = f"{settings.API_V1_PREFIX}/auth"


def check_origin(request: Request) -> None:
    origin = request.headers.get("origin")
    if origin and origin not in settings.CORS_ORIGINS and origin != str(request.base_url).rstrip("/"):
        raise HTTPException(403, "Untrusted origin")


def csrf_from_request(request: Request, header: str | None) -> str:
    cookie = request.cookies.get(CSRF_NAME)
    if not cookie or not header or not secrets.compare_digest(cookie.encode(), header.encode()):
        raise HTTPException(403, "Invalid CSRF token")
    return header


def set_session_cookies(response: Response, token: str, csrf: str) -> None:
    secure = settings.APP_ENV == "production"
    max_age = settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400
    response.set_cookie(
        REFRESH_NAME, token, httponly=True, secure=secure, samesite="lax",
        path=REFRESH_PATH, max_age=max_age,
    )
    response.set_cookie(
        CSRF_NAME, csrf, httponly=False, secure=secure, samesite="lax",
        path="/", max_age=max_age,
    )
    response.headers["Cache-Control"] = "no-store"


@router.post("/register", response_model=UserOut, status_code=201)
def register(payload: RegisterRequest, request: Request, db: Db):
    check_origin(request)
    return service.register(db, payload)


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, request: Request, response: Response, db: Db):
    check_origin(request)
    result, raw = service.login(db, payload)
    set_session_cookies(response, raw, result.csrf_token)
    return result


@router.post("/refresh", response_model=TokenResponse)
def refresh(
    request: Request, response: Response, db: Db,
    csrf_header: Annotated[str | None, Header(alias="X-CSRF-Token")] = None,
):
    check_origin(request)
    raw = request.cookies.get(REFRESH_NAME)
    if not raw:
        raise unauthorized("Refresh cookie missing")
    csrf = csrf_from_request(request, csrf_header)
    result, new_raw = service.refresh(db, raw, csrf)
    set_session_cookies(response, new_raw, result.csrf_token)
    return result


@router.post("/logout", status_code=204)
def logout(
    request: Request, db: Db,
    csrf_header: Annotated[str | None, Header(alias="X-CSRF-Token")] = None,
):
    check_origin(request)
    raw = request.cookies.get(REFRESH_NAME)
    if raw:
        csrf = csrf_from_request(request, csrf_header)
        try:
            service.logout(db, raw, csrf)
        except HTTPException as exc:
            if exc.status_code != 401:
                raise
            # An expired/invalid refresh token must not prevent local logout.
    response = Response(status_code=204)
    secure = settings.APP_ENV == "production"
    response.delete_cookie(REFRESH_NAME, path=REFRESH_PATH, secure=secure, httponly=True, samesite="lax")
    response.delete_cookie(CSRF_NAME, path="/", secure=secure, samesite="lax")
    response.headers["Cache-Control"] = "no-store"
    return response


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser):
    return user
