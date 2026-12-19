from fastapi import APIRouter

from . import lookups, operations, rental_billing, tariffs, vehicles
from .contracts import router as contracts

router = APIRouter()
for sub in (lookups.router, vehicles.router, tariffs.router, rental_billing.router, operations.router,
            operations.fines_router, operations.salik_router, contracts.router):
    router.include_router(sub)
