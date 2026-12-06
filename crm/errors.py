"""Typed CRM errors. Every error response body follows the order's required
shape: {"code": ..., "message": ..., "details": ...}."""
from __future__ import annotations

from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException


class CRMError(Exception):
    def __init__(self, status_code: int, code: str, message: str,
                 details: dict[str, Any] | None = None):
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or {}
        super().__init__(message)


def error_body(code: str, message: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"code": code, "message": message, "details": details or {}}


HTTP_CODE_MAP = {
    404: "CRM_ROUTE_NOT_FOUND",
    405: "CRM_METHOD_NOT_ALLOWED",
}


async def crm_error_handler(_request: Request, exc: CRMError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content=error_body(exc.code, exc.message, exc.details),
    )


async def http_exception_handler(_request: Request,
                                 exc: StarletteHTTPException) -> JSONResponse:
    """Route-level 404/405 (and other HTTPExceptions) also use the unified
    {code, message, details} envelope, not FastAPI's {detail: ...}."""
    code = HTTP_CODE_MAP.get(exc.status_code, f"CRM_HTTP_{exc.status_code}")
    return JSONResponse(
        status_code=exc.status_code,
        content=error_body(code, str(exc.detail)),
    )


async def validation_error_handler(_request: Request,
                                   exc: RequestValidationError) -> JSONResponse:
    """FastAPI's default 422 body ({detail: [...]}) is reshaped into the
    unified {code, message, details} error envelope."""
    return JSONResponse(
        status_code=422,
        content=error_body(
            "CRM_VALIDATION_ERROR",
            "Request validation failed.",
            {"errors": exc.errors()},
        ),
    )
