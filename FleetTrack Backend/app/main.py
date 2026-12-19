"""FastAPI application factory."""
import logging
import secrets
import time
from urllib.parse import urlparse

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import build_api_router
from app.core.config import get_settings
from app.core.exceptions import register_exception_handlers
from app.shared.deps import DbSession
from sqlalchemy import text

DEV_SECRET = "dev-only-session-secret-change-me-now!!"
log = logging.getLogger("app.request")

UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def create_app() -> FastAPI:
    settings = get_settings()
    logging.basicConfig(level=settings.log_level.upper(),
                        format="%(asctime)s %(levelname)s %(name)s %(message)s")
    if settings.environment.lower() in ("production", "prod"):
        if settings.session_secret == DEV_SECRET:
            raise RuntimeError("Set SESSION_SECRET (32+ random characters) before running in production")
        if not settings.session_cookie_secure:
            logging.getLogger("app").warning("SESSION_COOKIE_SECURE is off; turn it on when serving over HTTPS")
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

    @app.middleware("http")
    async def log_requests(request: Request, call_next):
        """One line per request (no bodies, no query strings, which can hold personal data)."""
        request_id = request.headers.get("x-request-id", "")[:64] or secrets.token_hex(8)
        start = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            log.exception("%s %s failed id=%s", request.method, request.url.path, request_id)
            response = JSONResponse({"error": {"code": "internal_error", "message": "Something went wrong on the server.",
                                               "details": {"requestId": request_id}}}, 500)
        ms = (time.perf_counter() - start) * 1000
        log.info("%s %s %s %.0fms id=%s", request.method, request.url.path, response.status_code, ms, request_id)
        response.headers["X-Request-ID"] = request_id
        return response

    register_exception_handlers(app)
    app.include_router(build_api_router(), prefix=settings.api_prefix)

    @app.get("/health", tags=["Health"], summary="The process is up")
    def health():
        return {"status": "ok"}

    @app.get("/health/ready", tags=["Health"], summary="The database answers")
    def ready(db: DbSession):
        try:
            db.execute(text("SELECT 1"))
        except Exception:
            logging.getLogger("app").exception("Database health check failed")
            return JSONResponse({"status": "unavailable", "database": "down"}, 503)
        return {"status": "ok", "database": "up"}

    return app


app = create_app()
