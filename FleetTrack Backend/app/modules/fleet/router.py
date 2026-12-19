from fastapi import APIRouter

from . import lookups, rental_billing, tariffs, vehicles
from .contracts import router as contracts

router = APIRouter()
for sub in (lookups.router, vehicles.router, tariffs.router, rental_billing.router, contracts.router):
    router.include_router(sub)
