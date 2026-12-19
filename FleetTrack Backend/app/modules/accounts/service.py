from datetime import datetime
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.accounting import ledger as gl
from app.accounting import party_balance
from app.accounting.ledger import Entry, VoucherRef
from app.accounting.party_balance import Allocation
from app.core.config import get_legacy_ids
from app.core.exceptions import BusinessRuleError, Conflict, NotFound
from app.db import models as m
from app.shared.deps import FinancialYearCtx
from app.shared.money import ZERO, d
from app.shared.pagination import PageParams, paginate

# Tables whose ledgerId column references tbl_AccountLedger; a ledger used in any can't be deleted.
LEDGER_REFERENCES = [
    m.LedgerPosting.ledgerId, m.PartyBalance.ledgerId, m.PaymentMaster.ledgerId, m.PaymentDetails.ledgerId,
    m.ReceiptMaster.ledgerId, m.ReceiptDetails.ledgerId, m.JournalDetails.ledgerId, m.ContraMaster.ledgerId,
    m.ContraDetails.ledgerId, m.SalesMaster.ledgerId, m.SalesMaster.salesAccount, m.PurchaseMaster.ledgerId,
    m.PurchaseMaster.purchaseAccount, m.PDCPayableMaster.ledgerId, m.PDCReceivableMaster.ledgerId,
    m.CreditNoteDetails.ledgerId, m.DebitNoteDetails.ledgerId, m.SalesQuotationMaster.ledgerId,
    m.PurchaseOrderMaster.ledgerId, m.DeliveryNoteMaster.ledgerId,
    m.VtContractMaster.CustomerId,  # rental contracts (fleet)
]


# ------------------------------------------------------------------ account groups
def group_descendants(db: Session, root_id: int) -> set[int]:
    rows = db.execute(select(m.AccountGroup.accountGroupId, m.AccountGroup.groupUnder)).all()
    children: dict[int, list[int]] = {}
    for gid, parent in rows:
        children.setdefault(parent, []).append(gid)
    found, stack = {root_id}, [root_id]
    while stack:
        for child in children.get(stack.pop(), []):
            if child not in found:
                found.add(child)
                stack.append(child)
    return found


def group_tree(db: Session) -> list[dict]:
    groups = db.scalars(select(m.AccountGroup).order_by(m.AccountGroup.accountGroupName)).all()
    nodes = {g.accountGroupId: {**{c.key: getattr(g, c.key) for c in g.__mapper__.column_attrs}, "children": []}
             for g in groups}
    roots = []
    for node in nodes.values():
        parent = nodes.get(node["groupUnder"])
        if parent is not None and parent is not node:
            parent["children"].append(node)
        else:
            roots.append(node)
    return roots


def save_group(db: Session, body, group_id: int | None = None) -> m.AccountGroup:
    dup = select(m.AccountGroup.accountGroupId).where(
        func.lower(m.AccountGroup.accountGroupName) == body.accountGroupName.lower())
    if group_id:
        dup = dup.where(m.AccountGroup.accountGroupId != group_id)
    if db.scalar(dup):
        raise Conflict(f"Account group '{body.accountGroupName}' already exists")
    parent = db.get(m.AccountGroup, body.groupUnder) if body.groupUnder else None
    if body.groupUnder and parent is None:
        raise NotFound(f"Parent group {body.groupUnder} not found")
    if group_id and body.groupUnder in group_descendants(db, group_id):
        raise BusinessRuleError("A group cannot be moved under itself or one of its sub-groups")
    group = db.get(m.AccountGroup, group_id) if group_id else m.AccountGroup(isDefault=False, extra1="", extra2="")
    if group is None:
        raise NotFound(f"Account group {group_id} not found")
    if group_id and group.isDefault and group.groupUnder != body.groupUnder:
        raise BusinessRuleError("Default groups cannot be moved")
    group.accountGroupName = body.accountGroupName
    group.groupUnder = body.groupUnder
    group.nature = body.nature or (parent.nature if parent else None)
    group.affectGrossProfit = body.affectGrossProfit or (parent.affectGrossProfit if parent else "No")
    group.narration = body.narration or ""
    group.extraDate = datetime.now()
    if not group.nature:
        raise BusinessRuleError("nature is required for a top-level group")
    db.add(group)
    db.commit()
    return group


def delete_group(db: Session, group_id: int) -> None:
    group = db.get(m.AccountGroup, group_id)
    if group is None:
        raise NotFound(f"Account group {group_id} not found")
    if group.isDefault:
        raise Conflict("Default account groups cannot be deleted")
    if db.scalar(select(m.AccountGroup.accountGroupId).where(m.AccountGroup.groupUnder == group_id).limit(1)):
        raise Conflict("The group has sub-groups")
    if db.scalar(select(m.AccountLedger.ledgerId).where(m.AccountLedger.accountGroupId == group_id).limit(1)):
        raise Conflict("The group has ledgers")
    db.delete(group)
    db.commit()


# ------------------------------------------------------------------ ledgers
def ledger_out(db: Session, ledger: m.AccountLedger) -> dict:
    out = {c.key: getattr(ledger, c.key) for c in ledger.__mapper__.column_attrs}
    group = db.get(m.AccountGroup, ledger.accountGroupId) if ledger.accountGroupId else None
    out["accountGroupName"] = group.accountGroupName if group else None
    return out


def list_ledgers(db: Session, page: PageParams, *, q: str | None = None, group_id: int | None = None,
                 include_subgroups: bool = True, mobile: str | None = None) -> dict:
    stmt = select(m.AccountLedger)
    if group_id is not None:
        ids = group_descendants(db, group_id) if include_subgroups else {group_id}
        stmt = stmt.where(m.AccountLedger.accountGroupId.in_(ids))
    if q:
        stmt = stmt.where(or_(m.AccountLedger.ledgerName.ilike(f"%{q}%"), m.AccountLedger.mailingName.ilike(f"%{q}%"),
                              m.AccountLedger.tin.ilike(f"%{q}%")))
    if mobile:
        stmt = stmt.where(m.AccountLedger.mobile.ilike(f"%{mobile}%"))
    data = paginate(db, stmt.order_by(m.AccountLedger.ledgerName), page)
    data["items"] = [ledger_out(db, x) for x in data["items"]]
    return data


def get_ledger(db: Session, ledger_id: int, *, group_ids: set[int] | None = None) -> m.AccountLedger:
    ledger = db.get(m.AccountLedger, ledger_id)
    if ledger is None or (group_ids is not None and ledger.accountGroupId not in group_ids):
        raise NotFound(f"Ledger {ledger_id} not found")
    return ledger


def _opening_ref(ledger: m.AccountLedger, fy: FinancialYearCtx) -> VoucherRef:
    ids = get_legacy_ids()
    return VoucherRef(ids.voucher_opening_balance, str(ledger.ledgerId), str(ledger.ledgerId), fy.fromDate,
                      fy.financialYearId)


def _post_opening(db: Session, ledger: m.AccountLedger, fy: FinancialYearCtx) -> None:
    """Mirror frmAccountLedger: the opening balance is a one-sided posting (voucher type 1, voucherNo =
    ledgerId) dated the first day of the year, plus an opening bill for bill-by-bill ledgers."""
    ref = _opening_ref(ledger, fy)
    gl.remove(db, ref.voucherTypeId, ref.voucherNo)
    party_balance.remove(db, ref.voucherTypeId, ref.voucherNo)
    amount = d(ledger.openingBalance)
    if amount <= 0:
        return
    side = "Dr" if (ledger.crOrDr or "Dr") == "Dr" else "Cr"
    entry = Entry(ledger.ledgerId, debit=amount) if side == "Dr" else Entry(ledger.ledgerId, credit=amount)
    gl.post(db, ref, [entry], require_balanced=False)
    if ledger.billByBill:
        party_balance.record(db, ledger_id=ledger.ledgerId, side=side, ref=ref,
                             allocations=[Allocation("New", amount, creditPeriod=ledger.creditPeriod or 0)])


def save_ledger(db: Session, body, fy: FinancialYearCtx, *, group_id: int, ledger_id: int | None = None) -> m.AccountLedger:
    if db.get(m.AccountGroup, group_id) is None:
        raise NotFound(f"Account group {group_id} not found")
    name = body.ledgerName.strip()
    dup = select(m.AccountLedger.ledgerId).where(func.lower(m.AccountLedger.ledgerName) == name.lower())
    if ledger_id:
        dup = dup.where(m.AccountLedger.ledgerId != ledger_id)
    if db.scalar(dup):
        raise Conflict(f"Ledger '{name}' already exists")
    if ledger_id:
        ledger = get_ledger(db, ledger_id)
        if ledger.isDefault and ledger.accountGroupId != group_id:
            raise BusinessRuleError("Default ledgers cannot change group")
    else:
        ledger = m.AccountLedger(isDefault=False, extra1="", extra2="")
        db.add(ledger)
    data = body.model_dump(exclude={"accountGroupId"})
    for key, value in data.items():
        setattr(ledger, key, value)
    ledger.ledgerName = name
    ledger.mailingName = body.mailingName or name
    ledger.accountGroupId = group_id
    ledger.extraDate = datetime.now()
    db.flush()
    _post_opening(db, ledger, fy)
    db.commit()
    return ledger


def delete_ledger(db: Session, ledger_id: int, fy: FinancialYearCtx, *, group_ids: set[int] | None = None) -> None:
    ledger = get_ledger(db, ledger_id, group_ids=group_ids)
    if ledger.isDefault:
        raise Conflict("Default ledgers cannot be deleted")
    opening_vt = get_legacy_ids().voucher_opening_balance
    for column in LEDGER_REFERENCES:
        stmt = select(column).where(column == ledger_id)
        if column.class_ in (m.LedgerPosting, m.PartyBalance):
            stmt = stmt.where(column.class_.voucherTypeId != opening_vt)
        if db.scalar(stmt.limit(1)) is not None:
            raise Conflict(f"'{ledger.ledgerName}' has transactions and cannot be deleted")
    gl.remove(db, opening_vt, str(ledger_id))
    party_balance.remove(db, opening_vt, str(ledger_id), force=True)
    db.delete(ledger)
    db.commit()


def ledger_balance(db: Session, ledger_id: int, *, upto: datetime | None = None) -> dict:
    ledger = get_ledger(db, ledger_id)
    stmt = select(func.coalesce(func.sum(m.LedgerPosting.debit), 0), func.coalesce(func.sum(m.LedgerPosting.credit), 0)
                  ).where(m.LedgerPosting.ledgerId == ledger_id)
    if upto:
        stmt = stmt.where(m.LedgerPosting.date <= upto)
    debit, credit = (d(x) for x in db.execute(stmt).one())
    bal = debit - credit
    return {"ledgerId": ledger_id, "ledgerName": ledger.ledgerName, "debit": debit, "credit": credit,
            "balance": abs(bal), "side": "Dr" if bal >= 0 else "Cr"}


def cash_and_bank_group_ids(db: Session) -> set[int]:
    ids = get_legacy_ids()
    return (group_descendants(db, ids.group_cash_in_hand) | group_descendants(db, ids.group_bank_account)
            | group_descendants(db, ids.group_bank_od))


def assert_cash_or_bank(db: Session, ledger_id: int) -> m.AccountLedger:
    ledger = get_ledger(db, ledger_id)
    if ledger.accountGroupId not in cash_and_bank_group_ids(db):
        raise BusinessRuleError(f"'{ledger.ledgerName}' is not a cash or bank account")
    return ledger


# ------------------------------------------------------------------ taxes
def tax_ledger_id(db: Session, tax: m.Tax) -> int | None:
    """The desktop app keeps one ledger per tax, named like the tax, under Duties & Taxes."""
    group = get_legacy_ids().group_duties_and_taxes
    return db.scalar(select(m.AccountLedger.ledgerId).where(
        m.AccountLedger.accountGroupId == group, func.lower(m.AccountLedger.ledgerName) == (tax.taxName or "").lower()))


def tax_out(db: Session, tax: m.Tax) -> dict:
    return {**{c.key: getattr(tax, c.key) for c in tax.__mapper__.column_attrs}, "ledgerId": tax_ledger_id(db, tax)}


def save_tax(db: Session, body, tax_id: int | None = None) -> m.Tax:
    dup = select(m.Tax.taxId).where(func.lower(m.Tax.taxName) == body.taxName.lower())
    if tax_id:
        dup = dup.where(m.Tax.taxId != tax_id)
    if db.scalar(dup):
        raise Conflict(f"Tax '{body.taxName}' already exists")
    group = get_legacy_ids().group_duties_and_taxes
    if tax_id:
        tax = db.get(m.Tax, tax_id)
        if tax is None:
            raise NotFound(f"Tax {tax_id} not found")
        ledger = db.get(m.AccountLedger, tax_ledger_id(db, tax)) if tax_ledger_id(db, tax) else None
    else:
        tax, ledger = m.Tax(extra1="", extra2=""), None
        db.add(tax)
    for key, value in body.model_dump().items():
        setattr(tax, key, value)
    tax.extraDate = datetime.now()
    if ledger is None:
        ledger = m.AccountLedger(accountGroupId=group, openingBalance=ZERO, crOrDr="Cr", isDefault=False,
                                 billByBill=False, creditPeriod=0, creditLimit=ZERO, extra1="", extra2="")
        db.add(ledger)
    ledger.ledgerName = ledger.mailingName = body.taxName
    ledger.extraDate = datetime.now()
    db.commit()
    return tax


def delete_tax(db: Session, tax_id: int) -> None:
    tax = db.get(m.Tax, tax_id)
    if tax is None:
        raise NotFound(f"Tax {tax_id} not found")
    for column in (m.Product.taxId, m.SalesDetails.taxId, m.SalesBillTax.taxId, m.PurchaseDetails.taxId,
                   m.PurchaseBillTax.taxId):
        if db.scalar(select(column).where(column == tax_id).limit(1)) is not None:
            raise Conflict(f"Tax '{tax.taxName}' is in use and cannot be deleted")
    ledger_id = tax_ledger_id(db, tax)
    if ledger_id and db.scalar(select(m.LedgerPosting.ledgerId).where(m.LedgerPosting.ledgerId == ledger_id).limit(1)):
        raise Conflict(f"The ledger of tax '{tax.taxName}' has postings")
    if ledger_id:
        db.delete(db.get(m.AccountLedger, ledger_id))
    db.delete(tax)
    db.commit()


def tax_rate(db: Session, tax_id: int | None) -> Decimal:
    if not tax_id:
        return ZERO
    tax = db.get(m.Tax, tax_id)
    if tax is None:
        raise NotFound(f"Tax {tax_id} not found")
    return d(tax.rate)
