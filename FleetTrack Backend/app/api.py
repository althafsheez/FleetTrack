"""Every module router, mounted under the API prefix. Everything except /auth needs a session."""
from fastapi import APIRouter, Depends

from app.modules.accounts.router import router as accounts_router
from app.modules.admin.router import router as admin_router
from app.modules.auth.router import router as auth_router
from app.modules.masters.router import build as build_masters
from app.shared.deps import get_current_user


def build_api_router() -> APIRouter:
    api = APIRouter()
    api.include_router(auth_router)
    protected = APIRouter(dependencies=[Depends(get_current_user)])
    protected.include_router(admin_router)
    protected.include_router(accounts_router)
    protected.include_router(build_masters())
    for router in _module_routers():
        protected.include_router(router)
    api.include_router(protected)
    return api


def _module_routers() -> list[APIRouter]:
    """Transaction and report modules (imported lazily so each can be developed in isolation)."""
    import importlib
    routers = []
    for name in ("vouchers", "inventory", "sales", "purchase", "payroll", "fleet", "banking", "reports", "lookups", "prints", "assets"):
        try:
            module = importlib.import_module(f"app.modules.{name}.router")
        except ModuleNotFoundError as exc:
            if exc.name == f"app.modules.{name}" or exc.name == f"app.modules.{name}.router":
                continue
            raise
        routers.append(module.router)
    return routers
