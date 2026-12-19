from fastapi import APIRouter

from app.shared.documents_api import build_document_router

from . import services as s
from .schemas import CashVoucherIn, ContraVoucherIn, JournalVoucherIn, PdcClearanceIn, PdcIn

router = APIRouter()
TAG = "Vouchers"
for service, prefix, form, body in [
    (s.payment, "/payment-vouchers", "frmPaymentVoucher", CashVoucherIn),
    (s.receipt, "/receipt-vouchers", "frmReceiptVoucher", CashVoucherIn),
    (s.journal, "/journal-vouchers", "frmJournalVoucher", JournalVoucherIn),
    (s.contra, "/contra-vouchers", "frmContraVoucher", ContraVoucherIn),
    (s.credit_note, "/credit-notes", "frmCreditNote", JournalVoucherIn),
    (s.debit_note, "/debit-notes", "frmDebitNote", JournalVoucherIn),
    (s.pdc_payable, "/pdc-payables", "frmPdcPayable", PdcIn),
    (s.pdc_receivable, "/pdc-receivables", "frmPdcReceivable", PdcIn),
    (s.pdc_clearance, "/pdc-clearances", "frmPdcClearance", PdcClearanceIn),
]:
    router.include_router(build_document_router(service, prefix=prefix, tag=f"{TAG}: {service.label}s",
                                                form_name=form, body_model=body))
