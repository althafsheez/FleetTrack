from datetime import datetime

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select

from app.accounting import party_balance
from app.core.config import get_legacy_ids
from app.core.exceptions import NotFound
from app.db import models as m
from app.shared.deps import DbSession, FinancialYearDep, require_privilege
from app.shared.pagination import PageParams, page_params, paginate
from app.shared.schemas import Page

from . import service
from .schemas import (AccountGroupIn, AccountGroupNode, AccountGroupOut, LedgerBalance, LedgerIn, LedgerOut,
                      OpenBillOut, PartyIn, TaxIn, TaxOut)

router = APIRouter()

# ------------------------------------------------------------------ account groups
groups = APIRouter(prefix="/account-groups", tags=["Accounts: Chart of accounts"])
GROUP_VIEW, GROUP_SAVE = require_privilege("frmAccountGroup", "View"), require_privilege("frmAccountGroup", "Save")


@groups.get("", response_model=list[AccountGroupOut], dependencies=[GROUP_VIEW])
def list_groups(db: DbSession):
    return db.scalars(select(m.AccountGroup).order_by(m.AccountGroup.accountGroupName)).all()


@groups.get("/tree", response_model=list[AccountGroupNode], dependencies=[GROUP_VIEW])
def tree(db: DbSession):
    return service.group_tree(db)


@groups.get("/{group_id}", response_model=AccountGroupOut, dependencies=[GROUP_VIEW])
def get_group(group_id: int, db: DbSession):
    group = db.get(m.AccountGroup, group_id)
    if group is None:
        raise NotFound(f"Account group {group_id} not found")
    return group


@groups.post("", response_model=AccountGroupOut, status_code=201, dependencies=[GROUP_SAVE])
def create_group(body: AccountGroupIn, db: DbSession):
    return service.save_group(db, body)


@groups.put("/{group_id}", response_model=AccountGroupOut, dependencies=[GROUP_SAVE])
def update_group(group_id: int, body: AccountGroupIn, db: DbSession):
    return service.save_group(db, body, group_id)


@groups.delete("/{group_id}", status_code=204, dependencies=[require_privilege("frmAccountGroup", "Delete")])
def delete_group(group_id: int, db: DbSession):
    service.delete_group(db, group_id)


# ------------------------------------------------------------------ ledgers / customers / suppliers
def _party_router(prefix: str, tag: str, form: str, group_attr: str | None, body_model):
    r = APIRouter(prefix=prefix, tags=[tag])
    view, save, remove = (require_privilege(form, a) for a in ("View", "Save", "Delete"))

    def fixed_group() -> int | None:
        return getattr(get_legacy_ids(), group_attr) if group_attr else None

    def scope(db) -> set[int] | None:
        g = fixed_group()
        return service.group_descendants(db, g) if g is not None else None

    @r.get("", response_model=Page[LedgerOut], dependencies=[view])
    def list_(db: DbSession, q: str | None = None, mobile: str | None = None,
              accountGroupId: int | None = Query(None, description="Ledgers only: filter by group (and sub-groups)"),
              page: PageParams = Depends(page_params)):
        return service.list_ledgers(db, page, q=q, mobile=mobile, group_id=fixed_group() or accountGroupId)

    @r.get("/{ledger_id}", response_model=LedgerOut, dependencies=[view])
    def get_(ledger_id: int, db: DbSession):
        return service.ledger_out(db, service.get_ledger(db, ledger_id, group_ids=scope(db)))

    @r.post("", response_model=LedgerOut, status_code=201, dependencies=[save])
    def create_(body: body_model, db: DbSession, fy: FinancialYearDep):
        group = fixed_group() or body.accountGroupId
        return service.ledger_out(db, service.save_ledger(db, body, fy, group_id=group))

    @r.put("/{ledger_id}", response_model=LedgerOut, dependencies=[save])
    def update_(ledger_id: int, body: body_model, db: DbSession, fy: FinancialYearDep):
        current = service.get_ledger(db, ledger_id, group_ids=scope(db))
        group = fixed_group() or body.accountGroupId
        if fixed_group() is not None:
            group = current.accountGroupId  # keep sub-group placement
        return service.ledger_out(db, service.save_ledger(db, body, fy, group_id=group, ledger_id=ledger_id))

    @r.delete("/{ledger_id}", status_code=204, dependencies=[remove])
    def delete_(ledger_id: int, db: DbSession, fy: FinancialYearDep):
        service.delete_ledger(db, ledger_id, fy, group_ids=scope(db))

    @r.get("/{ledger_id}/balance", response_model=LedgerBalance, dependencies=[view])
    def balance_(ledger_id: int, db: DbSession, upto: datetime | None = None):
        service.get_ledger(db, ledger_id, group_ids=scope(db))
        return service.ledger_balance(db, ledger_id, upto=upto)

    @r.get("/{ledger_id}/open-bills", response_model=list[OpenBillOut], dependencies=[view],
           summary="Outstanding bills for bill-wise allocation (New/OnAccount references not fully settled)")
    def open_bills_(ledger_id: int, db: DbSession, asOf: datetime | None = None, includeSettled: bool = False):
        service.get_ledger(db, ledger_id, group_ids=scope(db))
        return [b.__dict__ for b in party_balance.open_bills(db, ledger_id, as_of=asOf, include_settled=includeSettled)]

    return r


lookups = APIRouter(prefix="/lookups", tags=["Accounts: Chart of accounts"])


@lookups.get("/cash-bank-ledgers", response_model=list[LedgerOut], summary="Cash-in-hand, bank and bank OD ledgers")
def cash_bank(db: DbSession):
    ids = service.cash_and_bank_group_ids(db)
    rows = db.scalars(select(m.AccountLedger).where(m.AccountLedger.accountGroupId.in_(ids))
                      .order_by(m.AccountLedger.ledgerName))
    return [service.ledger_out(db, x) for x in rows]


@lookups.get("/party-ledgers", response_model=list[LedgerOut], summary="Customers and suppliers")
def parties(db: DbSession, q: str | None = None):
    ids = get_legacy_ids()
    groups_ = service.group_descendants(db, ids.group_sundry_debtors) | service.group_descendants(db, ids.group_sundry_creditors)
    stmt = select(m.AccountLedger).where(m.AccountLedger.accountGroupId.in_(groups_))
    if q:
        stmt = stmt.where(m.AccountLedger.ledgerName.ilike(f"%{q}%"))
    return [service.ledger_out(db, x) for x in db.scalars(stmt.order_by(m.AccountLedger.ledgerName).limit(200))]


# ------------------------------------------------------------------ taxes
taxes = APIRouter(prefix="/taxes", tags=["Accounts: Taxes"])


@taxes.get("", response_model=Page[TaxOut], dependencies=[require_privilege("frmTax", "View")])
def list_taxes(db: DbSession, active: bool | None = None, page: PageParams = Depends(page_params)):
    stmt = select(m.Tax)
    if active is not None:
        stmt = stmt.where(m.Tax.isActive == active)
    data = paginate(db, stmt.order_by(m.Tax.taxName), page)
    data["items"] = [service.tax_out(db, t) for t in data["items"]]
    return data


@taxes.get("/{tax_id}", response_model=TaxOut, dependencies=[require_privilege("frmTax", "View")])
def get_tax(tax_id: int, db: DbSession):
    tax = db.get(m.Tax, tax_id)
    if tax is None:
        raise NotFound(f"Tax {tax_id} not found")
    return service.tax_out(db, tax)


@taxes.post("", response_model=TaxOut, status_code=201, dependencies=[require_privilege("frmTax", "Save")],
            summary="Create a tax and its ledger under Duties & Taxes")
def create_tax(body: TaxIn, db: DbSession):
    return service.tax_out(db, service.save_tax(db, body))


@taxes.put("/{tax_id}", response_model=TaxOut, dependencies=[require_privilege("frmTax", "Save")])
def update_tax(tax_id: int, body: TaxIn, db: DbSession):
    return service.tax_out(db, service.save_tax(db, body, tax_id))


@taxes.delete("/{tax_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[require_privilege("frmTax", "Delete")])
def delete_tax(tax_id: int, db: DbSession):
    service.delete_tax(db, tax_id)


router.include_router(groups)
router.include_router(lookups)
router.include_router(_party_router("/ledgers", "Accounts: Ledgers", "frmAccountLedger", None, LedgerIn))
router.include_router(_party_router("/customers", "Accounts: Customers", "frmCustomer", "group_sundry_debtors", PartyIn))
router.include_router(_party_router("/suppliers", "Accounts: Suppliers", "frmSupplier", "group_sundry_creditors", PartyIn))
router.include_router(taxes)
