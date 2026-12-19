from fastapi import APIRouter

from app.shared.documents_api import build_document_router

from . import services as s
from .schemas import PurchaseInvoiceIn, PurchaseOrderIn

router = APIRouter()
for service, prefix, form, body in [
    (s.purchase_invoice, "/purchase-invoices", "frmPurchaseInvoice", PurchaseInvoiceIn),
    (s.purchase_order, "/purchase-orders", "frmPurchaseOrder", PurchaseOrderIn),
]:
    router.include_router(build_document_router(service, prefix=prefix, tag=f"Purchase: {service.label}s",
                                                form_name=form, body_model=body))
