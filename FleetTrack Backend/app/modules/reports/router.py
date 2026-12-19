"""Report endpoints. Every report takes ``format=json|pdf|xlsx``; dates default to the financial year."""
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Query

from app.shared.deps import DbSession, FinancialYearDep, require_privilege

from . import service as s
from .export import Format, respond

router = APIRouter(prefix="/reports", tags=["Reports"])
FormatQ = Query("json", description="json, pdf or xlsx")


def _range(fy, start: datetime | None, end: datetime | None):
    return s.start_of(start or fy.fromDate), s.end_of(end or min(fy.toDate, datetime.now().replace(hour=23, minute=59)))


def _as_of(fy, as_of: datetime | None):
    return s.end_of(as_of or min(fy.toDate, datetime.now()))


@router.get("/trial-balance", dependencies=[require_privilege("frmTrialBalance", "View")])
def trial_balance(db: DbSession, fy: FinancialYearDep, fromDate: datetime | None = None, toDate: datetime | None = None,
                  groupwise: bool = False, format: Format = FormatQ):
    return respond(s.trial_balance(db, fy, *_range(fy, fromDate, toDate), groupwise=groupwise), format)


@router.get("/profit-and-loss", dependencies=[require_privilege("frmProfitAndLoss", "View")])
def profit_and_loss(db: DbSession, fy: FinancialYearDep, fromDate: datetime | None = None, toDate: datetime | None = None,
                    format: Format = FormatQ):
    return respond(s.profit_and_loss(db, fy, *_range(fy, fromDate, toDate)), format)


@router.get("/balance-sheet", dependencies=[require_privilege("frmBalanceSheet", "View")])
def balance_sheet(db: DbSession, fy: FinancialYearDep, asOf: datetime | None = None, format: Format = FormatQ):
    return respond(s.balance_sheet(db, fy, _as_of(fy, asOf)), format)


@router.get("/ledger-statement", dependencies=[require_privilege("frmAccountLedgerReport", "View")])
def ledger_statement(db: DbSession, fy: FinancialYearDep, ledgerId: int, fromDate: datetime | None = None,
                     toDate: datetime | None = None, format: Format = FormatQ):
    return respond(s.ledger_statement(db, ledgerId, *_range(fy, fromDate, toDate), fy), format)


@router.get("/day-book", dependencies=[require_privilege("frmDayBook", "View")])
def day_book(db: DbSession, fy: FinancialYearDep, fromDate: datetime | None = None, toDate: datetime | None = None,
             voucherTypeId: int | None = None, format: Format = FormatQ):
    return respond(s.day_book(db, *_range(fy, fromDate, toDate), voucherTypeId), format)


@router.get("/cash-book", dependencies=[require_privilege("frmCashBankBookReport", "View")],
            summary="Cash or bank book (default: the cash ledger)")
def cash_book(db: DbSession, fy: FinancialYearDep, ledgerId: int | None = None, fromDate: datetime | None = None,
              toDate: datetime | None = None, format: Format = FormatQ):
    return respond(s.cash_book(db, ledgerId, *_range(fy, fromDate, toDate), fy), format)


@router.get("/outstanding", dependencies=[require_privilege("frmOutstandingReport", "View")])
def outstanding(db: DbSession, fy: FinancialYearDep, kind: Literal["debtors", "creditors"] = "debtors",
                asOf: datetime | None = None, billWise: bool = False, format: Format = FormatQ):
    return respond(s.outstanding(db, kind, _as_of(fy, asOf), bill_wise=billWise), format)


@router.get("/ageing", dependencies=[require_privilege("frmAgeingReport", "View")])
def ageing(db: DbSession, fy: FinancialYearDep, kind: Literal["debtors", "creditors"] = "debtors",
           asOf: datetime | None = None, basis: Literal["due", "bill"] = "due", format: Format = FormatQ):
    return respond(s.ageing(db, kind, _as_of(fy, asOf), basis=basis), format)


@router.get("/stock-summary", dependencies=[require_privilege("frmStockReport", "View")])
def stock_summary(db: DbSession, fy: FinancialYearDep, asOf: datetime | None = None, godownId: int | None = None,
                  format: Format = FormatQ):
    return respond(s.stock_summary(db, _as_of(fy, asOf), godownId), format)


@router.get("/stock-ledger", dependencies=[require_privilege("frmStockReport", "View")])
def stock_ledger(db: DbSession, fy: FinancialYearDep, productId: int, fromDate: datetime | None = None,
                 toDate: datetime | None = None, format: Format = FormatQ):
    return respond(s.stock_ledger(db, productId, *_range(fy, fromDate, toDate)), format)


@router.get("/vat", dependencies=[require_privilege("frmVatReturnReport", "View")])
def vat(db: DbSession, fy: FinancialYearDep, fromDate: datetime | None = None, toDate: datetime | None = None,
        format: Format = FormatQ):
    return respond(s.vat_report(db, *_range(fy, fromDate, toDate)), format)


@router.get("/sales-register", dependencies=[require_privilege("frmSalesReport", "View")])
def sales_register(db: DbSession, fy: FinancialYearDep, fromDate: datetime | None = None, toDate: datetime | None = None,
                   voucherTypeId: int | None = None, ledgerId: int | None = None, posted: bool | None = None,
                   format: Format = FormatQ):
    return respond(s.sales_register(db, *_range(fy, fromDate, toDate), voucher_type_id=voucherTypeId,
                                    ledger_id=ledgerId, posted=posted), format)


@router.get("/purchase-register", dependencies=[require_privilege("frmPurchaseReport", "View")])
def purchase_register(db: DbSession, fy: FinancialYearDep, fromDate: datetime | None = None,
                      toDate: datetime | None = None, ledgerId: int | None = None, posted: bool | None = None,
                      format: Format = FormatQ):
    return respond(s.purchase_register(db, *_range(fy, fromDate, toDate), ledger_id=ledgerId, posted=posted), format)


@router.get("/active-contracts", dependencies=[require_privilege("frmActiveContracts", "View")])
def active_contracts(db: DbSession, asOf: datetime | None = None, format: Format = FormatQ):
    return respond(s.active_contracts(db, asOf or datetime.now()), format)


@router.get("/vehicle-utilisation", dependencies=[require_privilege("frmActiveContracts", "View")])
def vehicle_utilisation(db: DbSession, fy: FinancialYearDep, fromDate: datetime | None = None,
                        toDate: datetime | None = None, format: Format = FormatQ):
    return respond(s.vehicle_utilisation(db, *_range(fy, fromDate, toDate)), format)
