"""Sanitize API validation and database errors."""
import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError, OperationalError, SQLAlchemyError

logger = logging.getLogger(__name__)


def install_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(RequestValidationError)
    async def validation_error(_request: Request, exc: RequestValidationError):
        # Never include Pydantic's input field: it may contain credentials.
        details = [
            {"loc": list(error["loc"]), "msg": error["msg"], "type": error["type"]}
            for error in exc.errors()
        ]
        return JSONResponse(status_code=422, content={"detail": details})

    @app.exception_handler(IntegrityError)
    async def integrity_error(_request: Request, _exc: IntegrityError):
        return JSONResponse(status_code=409, content={"detail": "Database constraint conflict"})

    @app.exception_handler(OperationalError)
    async def operational_error(_request: Request, exc: OperationalError):
        args = getattr(exc.orig, "args", ())
        code = args[0] if args else None
        if code == 3819:
            return JSONResponse(status_code=422, content={"detail": "Database check constraint violated"})
        if code in (1205, 1213):
            return JSONResponse(status_code=409, content={"detail": "Concurrent update; retry the request"})
        logger.warning("Database operation failed (code=%s)", code if isinstance(code, int) else "unknown")
        return JSONResponse(status_code=503, content={"detail": "Database temporarily unavailable"})

    @app.exception_handler(SQLAlchemyError)
    async def database_error(_request: Request, exc: SQLAlchemyError):
        logger.error("Database error: %s", type(exc).__name__)
        return JSONResponse(status_code=500, content={"detail": "Database operation failed"})
