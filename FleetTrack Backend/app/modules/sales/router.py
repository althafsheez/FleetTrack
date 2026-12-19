from fastapi import APIRouter

from app.shared.documents_api import build_document_router

from . import services as s
from .schemas import DeliveryNoteIn, SalesInvoiceIn, SalesQuotationIn, SalesReturnIn

router = APIRouter()
for service, prefix, form, body in [
    (s.sales_invoice, "/sales-invoices", "frmSalesInvoice", SalesInvoiceIn),
    (s.sales_return, "/sales-returns", "frmSalesReturn", SalesReturnIn),
    (s.sales_quotation, "/sales-quotations", "frmSalesQuotation", SalesQuotationIn),
    (s.delivery_note, "/delivery-notes", "frmDeliveryNote", DeliveryNoteIn),
]:
    router.include_router(build_document_router(service, prefix=prefix, tag=f"Sales: {service.label}s",
                                                form_name=form, body_model=body))
