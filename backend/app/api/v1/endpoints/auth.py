import secrets
import time
from typing import Annotated
from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Request, Response

from app.api.dependencies import CurrentUser, Db, unauthorized
from app.core.config import settings
from app.core.security_policy import policy, registration_enabled
from app.services.auth_throttle import enforce
from app.schemas.user import LoginRequest, RegisterRequest, TokenResponse, UserOut
from app.services import auth as service
from app.services import account
from app.core.recovery_policy import recovery
from app.schemas.account import ForgotPasswordRequest, ResetPasswordRequest, ChangePasswordRequest, ProfileUpdate
from app.services.recovery_mail import send_reset_email, send_password_changed

router = APIRouter(prefix="/auth", tags=["Authentication"])
REFRESH_NAME = "timesheet_refresh"
CSRF_NAME = "timesheet_csrf"
REFRESH_PATH = f"{settings.API_V1_PREFIX}/auth"


def check_origin(request: Request) -> None:
    origin = request.headers.get("origin")
    if settings.APP_ENV == "production":
        if origin != policy.public_origin:
            raise HTTPException(403, "Untrusted origin")
        return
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


@router.get("/policy")
def authentication_policy(response: Response) -> dict[str, bool]:
    response.headers["Cache-Control"] = "no-store"
    return {"registration_enabled": registration_enabled()}


@router.post("/register", response_model=UserOut, status_code=201)
def register(payload: RegisterRequest, request: Request, db: Db):
    check_origin(request)
    if not registration_enabled():
        raise HTTPException(403, "Public registration is disabled. Contact your administrator.")
    enforce(db, request, "register")
    return service.register(db, payload)


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, request: Request, response: Response, db: Db):
    check_origin(request)
    enforce(db, request, "login", email=str(payload.email))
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
    enforce(db, request, "refresh")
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
    return clear_session_cookies()


def clear_session_cookies() -> Response:
    response = Response(status_code=204)
    secure = settings.APP_ENV == "production"
    response.delete_cookie(REFRESH_NAME, path=REFRESH_PATH, secure=secure, httponly=True, samesite="lax")
    response.delete_cookie(CSRF_NAME, path="/", secure=secure, samesite="lax")
    response.headers["Cache-Control"] = "no-store"
    return response


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser):
    return user


@router.get("/recovery-policy")
def recovery_policy() -> dict[str, bool]:
    return {"recovery_enabled": recovery.delivery != "disabled"}


@router.post("/forgot-password", status_code=202)
def forgot_password(payload: ForgotPasswordRequest, request: Request, db: Db, tasks: BackgroundTasks):
    check_origin(request)
    if recovery.delivery == "disabled":
        raise HTTPException(503, "Password recovery is unavailable. Contact your administrator.")
    started = time.monotonic()
    enforce(db, request, "forgot", email=str(payload.email))
    result = account.issue_reset(db, str(payload.email))
    if result:
        tasks.add_task(send_reset_email, *result)
    # A minimum response time mitigates obvious lookup timing differences;
    # delivery occurs independently of the HTTP response.
    time.sleep(max(0.0, 0.15 - (time.monotonic() - started)))
    return {"message": "If the account is eligible, a reset link will be sent."}


@router.post("/reset-password", status_code=204)
def reset_password(payload: ResetPasswordRequest, request: Request, db: Db, tasks: BackgroundTasks):
    check_origin(request)
    if recovery.delivery == "disabled":
        raise HTTPException(503, "Password recovery is unavailable. Contact your administrator.")
    enforce(db, request, "reset")
    address = account.reset_password(db, payload.token.get_secret_value(), payload.new_password.get_secret_value())
    tasks.add_task(send_password_changed, address)
    return clear_session_cookies()


@router.patch("/me", response_model=UserOut)
def update_me(payload: ProfileUpdate, user: CurrentUser, db: Db):
    return account.update_profile(db, user.id, user.auth_version, payload.full_name)


@router.post("/change-password", status_code=204)
def change_password(payload: ChangePasswordRequest, request: Request, user: CurrentUser, db: Db, tasks: BackgroundTasks):
    check_origin(request)
    user_id, version = user.id, user.auth_version
    enforce(db, request, "change", email=str(user_id))
    address = account.change_password(db, user_id, version,
        payload.current_password.get_secret_value(), payload.new_password.get_secret_value())
    tasks.add_task(send_password_changed, address)
    return clear_session_cookies()


@router.post("/logout-all", status_code=204)
def logout_all(request: Request, user: CurrentUser, db: Db):
    check_origin(request)
    account.logout_all(db, user.id, user.auth_version)
    return clear_session_cookies()
