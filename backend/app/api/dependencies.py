from typing import Annotated

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt.exceptions import InvalidTokenError as JWTError
from sqlalchemy.orm import Session

from app.core.security import decode_token
from app.db.session import get_db
from app.models import User, UserRole

Db = Annotated[Session, Depends(get_db)]
bearer = HTTPBearer(auto_error=False)


def unauthorized(detail: str = "Invalid or expired credentials") -> HTTPException:
    return HTTPException(401, detail, headers={"WWW-Authenticate": "Bearer"})


def get_current_user(
    db: Db,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise unauthorized()
    try:
        claims = decode_token(credentials.credentials, "access")
    except JWTError:
        raise unauthorized() from None
    user = db.get(User, int(claims["sub"]))
    if user is None or not user.is_active or user.auth_version != claims["ver"]:
        raise unauthorized()
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_roles(*roles: UserRole):
    def dependency(user: CurrentUser) -> User:
        if user.role not in roles:
            raise HTTPException(403, "Insufficient permissions")
        return user
    return dependency


Admin = Annotated[User, Depends(require_roles(UserRole.ADMIN))]
Manager = Annotated[User, Depends(require_roles(UserRole.MANAGER))]
Employee = Annotated[User, Depends(require_roles(UserRole.EMPLOYEE))]
AdminOrManager = Annotated[User, Depends(require_roles(UserRole.ADMIN, UserRole.MANAGER))]
