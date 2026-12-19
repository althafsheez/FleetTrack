from fastapi import APIRouter, Depends, Query

from app.core.exceptions import NotFound
from app.db import models as m
from app.shared.deps import DbSession, FinancialYearDep, require_privilege
from app.shared.documents_api import build_document_router
from app.shared.pagination import PageParams, page_params
from app.shared.schemas import Page

from . import service
from .schemas import PhysicalStockIn, ProductIn, ProductOut, StockByGodown, StockJournalIn

router = APIRouter()
products = APIRouter(prefix="/products", tags=["Inventory: Products"])
VIEW, SAVE = require_privilege("frmProductCreation", "View"), require_privilege("frmProductCreation", "Save")


@products.get("", response_model=Page[ProductOut], dependencies=[VIEW])
def list_products(db: DbSession, q: str | None = Query(None, description="Name, code, part no or batch barcode"),
                  groupId: int | None = None, active: bool | None = None,
                  belowReorderLevel: bool = False, page: PageParams = Depends(page_params)):
    return service.list_products(db, page, q=q, group_id=groupId, active=active, below_reorder=belowReorderLevel)


@products.get("/{product_id}", response_model=ProductOut, dependencies=[VIEW])
def get_product(product_id: int, db: DbSession):
    product = db.get(m.Product, product_id)
    if product is None:
        raise NotFound(f"Product {product_id} not found")
    return service.product_out(db, product)


@products.get("/{product_id}/stock", response_model=list[StockByGodown], dependencies=[VIEW],
              summary="Stock on hand by godown and batch")
def product_stock(product_id: int, db: DbSession):
    get_product(product_id, db)
    return service.stock_by_location(db, product_id)


@products.post("", response_model=ProductOut, status_code=201, dependencies=[SAVE])
def create_product(body: ProductIn, db: DbSession, fy: FinancialYearDep):
    return service.product_out(db, service.save_product(db, body, fy))


@products.put("/{product_id}", response_model=ProductOut, dependencies=[SAVE])
def update_product(product_id: int, body: ProductIn, db: DbSession, fy: FinancialYearDep):
    return service.product_out(db, service.save_product(db, body, fy, product_id))


@products.delete("/{product_id}", status_code=204, dependencies=[require_privilege("frmProductCreation", "Delete")])
def delete_product(product_id: int, db: DbSession):
    service.delete_product(db, product_id)


router.include_router(products)
router.include_router(build_document_router(service.stock_journal, prefix="/stock-journals",
                                            tag="Inventory: Stock journals", form_name="frmStockJournal",
                                            body_model=StockJournalIn))
router.include_router(build_document_router(service.physical_stock, prefix="/physical-stocks",
                                            tag="Inventory: Physical stock", form_name="frmPhysicalStock",
                                            body_model=PhysicalStockIn))
