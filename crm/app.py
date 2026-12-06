"""FastAPI application factory. Run: uvicorn crm.app:app"""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from .api.contacts import internal_router, router
from .errors import (CRMError, crm_error_handler, http_exception_handler,
                     validation_error_handler)


def create_app() -> FastAPI:
    app = FastAPI(title="CRM Contact API", version="1.0.0")
    app.include_router(router)
    app.include_router(internal_router)
    app.add_exception_handler(CRMError, crm_error_handler)
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    return app


app = create_app()
