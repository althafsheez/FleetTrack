"""FastAPI application factory."""
import logging
from urllib.parse import urlparse

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import build_api_router
from app.core.config import get_settings
from app.core.exceptions import register_exception_handlers

UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def create_app() -> FastAPI:
    settings = get_settings()
    logging.basicConfig(level=logging.INFO)
    app = FastAPI(
        title=settings.app_name,
        version="1.0.0",
        description=(
            "Web backend for the Balance ERP (accounts, sales, purchase, inventory, payroll, fleet) "
            "running on the legacy SQL Server database. Sign in with POST /auth/login; the session "
            "is an HttpOnly cookie, so browsers must send requests with credentials included."
        ),
    )
    app.add_middleware(
        CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Accept", "Origin", "X-Requested-With", "X-Financial-Year-Id"],
        expose_headers=["Content-Disposition"],
    )

    allowed = {o.rstrip("/") for o in settings.cors_origins}

    @app.middleware("http")
    async def reject_cross_site_writes(request: Request, call_next):
        """CSRF guard for cookie sessions: a state-changing request that names an Origin must come
        from an allowed origin or from the API's own host."""
        origin = request.headers.get("origin")
        if request.method in UNSAFE_METHODS and origin:
            same_host = urlparse(origin).netloc == request.url.netloc
            if origin.rstrip("/") not in allowed and not same_host:
                return JSONResponse({"error": {"code": "forbidden", "message": "Cross-site request blocked"}}, 403)
        return await call_next(request)

    register_exception_handlers(app)
    app.include_router(build_api_router(), prefix=settings.api_prefix)

    @app.get("/health", tags=["Health"])
    def health():
        return {"status": "ok"}

    return app


app = create_app()
