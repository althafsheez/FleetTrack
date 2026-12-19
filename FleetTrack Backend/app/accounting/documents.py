"""Generic lifecycle for master/detail vouchers.

Every transaction screen in the desktop app follows the same shape: a master row, detail rows,
and side effects keyed by (voucherTypeId, voucherNo) in tbl_LedgerPosting, tbl_PartyBalance and
tbl_StockPosting. ``DocumentService`` implements that shape once; each module only describes its
tables, how to build the rows, and which postings they produce.

Editing a voucher reverts every effect, rewrites the details and re-applies — the same strategy the
desktop app uses, and the only one that keeps postings consistent with the document.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, ClassVar

from sqlalchemy import delete, func, insert, select
from sqlalchemy.orm import Session

from app.accounting import audit, ledger, party_balance, stock
from app.accounting.ledger import VoucherRef
from app.accounting.numbering import assign_voucher_number
from app.accounting.party_balance import Allocation
from app.accounting.voucher_types import get_voucher_type
from app.core.exceptions import BusinessRuleError, NotFound
from app.db.models import AccountLedger, VoucherType
from app.shared.deps import CurrentUser, FinancialYearCtx
from app.shared.money import ZERO, d
from app.shared.pagination import PageParams, paginate

AllocationMap = dict[int, list[Allocation]]


@dataclass
class Loaded:
    master: Any
    details: list[Any]


class DocumentService:
    master: ClassVar[type]
    detail: ClassVar[type | None] = None
    detail_fk: ClassVar[str | None] = None
    type_of_voucher: ClassVar[str]
    label: ClassVar[str] = "Voucher"
    supports_draft: ClassVar[bool] = False
    has_accounting: ClassVar[bool] = True   # False for orders/quotations: numbering only
    balanced: ClassVar[bool] = True

    # ------------------------------------------------------------------ hooks
    def master_values(self, db: Session, payload) -> dict:
        raise NotImplementedError

    def detail_values(self, db: Session, payload) -> list[dict]:
        return []

    def allocations(self, db: Session, payload) -> AllocationMap:
        """Bill references per party ledger, derived from the request."""
        return {}

    def apply(self, db: Session, master, details: list, ref: VoucherRef, allocations: AllocationMap) -> None:
        """Write ledger/party/stock effects. Called only for posted vouchers."""

    def validate(self, db: Session, payload, values: dict, details: list[dict], master_id: int | None = None) -> None:
        """Extra business rules, run before anything is written."""

    def total_of(self, master) -> Decimal:
        for attr in ("grandTotal", "totalAmount", "amount"):
            if hasattr(master, attr):
                return d(getattr(master, attr))
        return ZERO

    # ------------------------------------------------------------------ helpers
    @property
    def pk(self):
        return self.master.__mapper__.primary_key[0]

    @property
    def detail_pk(self):
        return self.detail.__mapper__.primary_key[0]

    def ref_of(self, master) -> VoucherRef:
        return VoucherRef(master.voucherTypeId, master.voucherNo, master.invoiceNo or master.voucherNo,
                          master.date, master.financialYearId)

    def _check_date(self, fy: FinancialYearCtx, when: datetime) -> None:
        if not fy.contains(when):
            raise BusinessRuleError(
                f"Date {when:%Y-%m-%d} is outside the financial year "
                f"{fy.fromDate:%Y-%m-%d} – {fy.toDate:%Y-%m-%d}"
            )

    def _is_posted(self, master) -> bool:
        return getattr(master, "isPosted", True) is not False

    def _set(self, obj, values: dict) -> None:
        for key, value in values.items():
            if hasattr(obj, key):
                setattr(obj, key, value)

    def _write_details(self, db: Session, master, rows: list[dict]) -> list:
        if self.detail is None:
            return []
        objs = []
        for index, values in enumerate(rows, start=1):
            obj = self.detail(**{k: v for k, v in values.items() if hasattr(self.detail, k)})
            setattr(obj, self.detail_fk, getattr(master, self.pk.key))
            for slno in ("slNo", "slno"):
                if hasattr(obj, slno) and getattr(obj, slno) is None:
                    setattr(obj, slno, index)
            if hasattr(obj, "extraDate"):
                obj.extraDate = datetime.now()
            objs.append(obj)
        db.add_all(objs)
        db.flush()
        return objs

    def _delete_details(self, db: Session, master) -> None:
        if self.detail is not None:
            fk = getattr(self.detail, self.detail_fk)
            db.execute(delete(self.detail).where(fk == getattr(master, self.pk.key)))

    def _apply_effects(self, db: Session, master, details: list, allocations: AllocationMap) -> None:
        if not self.has_accounting:
            return
        if self._is_posted(master):
            self.apply(db, master, details, self.ref_of(master), allocations)
        else:
            ref = self.ref_of(master)
            for ledger_id, allocs in allocations.items():
                party_balance.record(db, ledger_id=ledger_id, side=self.party_side(), ref=ref,
                                     allocations=allocs, unposted=True)

    def party_side(self) -> str:
        """Side the party is posted on; only used to store draft allocations."""
        return "Dr"

    def revert(self, db: Session, master, *, force: bool = False) -> None:
        ref = self.ref_of(master)
        party_balance.remove(db, ref.voucherTypeId, ref.voucherNo, force=force)
        party_balance.remove_unposted(db, ref.voucherTypeId, ref.voucherNo)
        ledger.remove(db, ref.voucherTypeId, ref.voucherNo)
        stock.remove(db, ref.voucherTypeId, ref.voucherNo)

    # ------------------------------------------------------------------ queries
    def get(self, db: Session, master_id: int) -> Loaded:
        master = db.get(self.master, master_id)
        if master is None:
            raise NotFound(f"{self.label} {master_id} not found")
        details = []
        if self.detail is not None:
            fk = getattr(self.detail, self.detail_fk)
            details = list(db.scalars(select(self.detail).where(fk == master_id).order_by(self.detail_pk)))
        return Loaded(master, details)

    def list(self, db: Session, page: PageParams, *, from_date: datetime | None = None,
             to_date: datetime | None = None, voucher_type_id: int | None = None,
             voucher_no: str | None = None, ledger_id: int | None = None, posted: bool | None = None,
             financial_year_id: int | None = None, amount: Decimal | None = None,
             detail_ledger_id: int | None = None, cheque_no: str | None = None,
             master_type: str | None = None) -> dict:
        m = self.master
        stmt = select(m, VoucherType.voucherTypeName).join(
            VoucherType, VoucherType.voucherTypeId == m.voucherTypeId, isouter=True)
        if hasattr(m, "ledgerId"):
            stmt = stmt.add_columns(AccountLedger.ledgerName).join(
                AccountLedger, AccountLedger.ledgerId == m.ledgerId, isouter=True)
        if from_date:
            stmt = stmt.where(m.date >= from_date)
        if to_date:
            stmt = stmt.where(m.date <= to_date)
        if voucher_type_id:
            stmt = stmt.where(m.voucherTypeId == voucher_type_id)
        else:
            vt_ids = select(VoucherType.voucherTypeId).where(
                func.lower(VoucherType.typeOfVoucher) == self.type_of_voucher.lower())
            stmt = stmt.where(m.voucherTypeId.in_(vt_ids))
        if voucher_no:
            stmt = stmt.where((m.invoiceNo == voucher_no) | (m.voucherNo == voucher_no))
        if ledger_id and hasattr(m, "ledgerId"):
            stmt = stmt.where(m.ledgerId == ledger_id)
        if posted is not None and hasattr(m, "isPosted"):
            stmt = stmt.where(m.isPosted == posted)
        if financial_year_id and hasattr(m, "financialYearId"):
            stmt = stmt.where(m.financialYearId == financial_year_id)
        if amount is not None:
            for attr in ("totalAmount", "grandTotal", "amount"):
                if hasattr(m, attr):
                    stmt = stmt.where(getattr(m, attr) == amount)
                    break
        if master_type and hasattr(m, "type"):
            stmt = stmt.where(m.type == master_type)
        det = self.detail
        if det is not None and (detail_ledger_id or cheque_no):
            fk = getattr(det, self.detail_fk)
            sub = select(fk)
            if detail_ledger_id and hasattr(det, "ledgerId"):
                sub = sub.where(det.ledgerId == detail_ledger_id)
            if cheque_no and hasattr(det, "chequeNo"):
                sub = sub.where(det.chequeNo == cheque_no)
            stmt = stmt.where(self.pk.in_(sub))
        elif cheque_no and hasattr(m, "chequeNo"):
            stmt = stmt.where(m.chequeNo == cheque_no)
        stmt = stmt.order_by(m.date.desc(), self.pk.desc())
        page_data = paginate(db, stmt, page, scalars=False)
        items = []
        for row in page_data["items"]:
            obj = row[m.__name__]
            item = {c.key: getattr(obj, c.key) for c in m.__mapper__.column_attrs}
            item["voucherTypeName"] = row.get("voucherTypeName")
            if "ledgerName" in row:
                item["ledgerName"] = row["ledgerName"]
            items.append(item)
        page_data["items"] = items
        self._add_line_summary(db, items)
        return page_data

    def _add_line_summary(self, db: Session, items: list[dict]) -> None:
        """Register rows show the line accounts and line count (one query for the whole page)."""
        det = self.detail
        if det is None or not hasattr(det, "ledgerId") or not items:
            return
        fk = getattr(det, self.detail_fk)
        ids = [i[self.pk.key] for i in items]
        rows = db.execute(select(fk, AccountLedger.ledgerName).join(
            AccountLedger, AccountLedger.ledgerId == det.ledgerId, isouter=True).where(fk.in_(ids))).all()
        names: dict[int, list[str]] = defaultdict(list)
        for master_id, name in rows:
            names[master_id].append(name or "")
        for item in items:
            item["detailAccountNames"] = names.get(item[self.pk.key], [])
            item["lineCount"] = len(item["detailAccountNames"])

    # ------------------------------------------------------------------ commands
    def create(self, db: Session, payload, user: CurrentUser, fy: FinancialYearCtx):
        vt = get_voucher_type(db, payload.voucherTypeId, self.type_of_voucher)
        values = self.master_values(db, payload)
        self._check_date(fy, values["date"])
        details = self.detail_values(db, payload)
        self.validate(db, payload, values, details)
        allocations = self.allocations(db, payload)
        number = assign_voucher_number(db, self.master, vt, values["date"], getattr(payload, "voucherNo", None))
        master = self.master()
        self._set(master, {
            **values, "voucherTypeId": vt.voucherTypeId, "voucherNo": number.voucherNo,
            "invoiceNo": number.invoiceNo, "suffixPrefixId": number.suffixPrefixId,
            "financialYearId": fy.financialYearId, "userId": user.userId,
            "extraDate": datetime.now(), "extra1": values.get("extra1", ""), "extra2": values.get("extra2", ""),
        })
        if self.supports_draft:
            master.isPosted = bool(getattr(payload, "post", True))
        db.add(master)
        db.flush()
        detail_objs = self._write_details(db, master, details)
        self.write_extra(db, master, payload)
        self._apply_effects(db, master, detail_objs, allocations)
        audit.record(db, "Adding", amount=self.total_of(master), voucher_type_id=master.voucherTypeId,
                     voucher_no=master.voucherNo, user_id=user.userId)
        db.commit()
        return self.get(db, getattr(master, self.pk.key))

    def update(self, db: Session, master_id: int, payload, user: CurrentUser, fy: FinancialYearCtx):
        self.before_update(db, master_id)
        loaded = self.get(db, master_id)
        master = loaded.master
        if payload.voucherTypeId != master.voucherTypeId:
            raise BusinessRuleError("The voucher type of an existing voucher cannot be changed")
        vt = get_voucher_type(db, master.voucherTypeId, self.type_of_voucher)
        values = self.master_values(db, payload)
        self._check_date(fy, values["date"])
        details = self.detail_values(db, payload)
        self.validate(db, payload, values, details, master_id)
        allocations = self.allocations(db, payload)
        self.revert(db, master)
        new_no = getattr(payload, "voucherNo", None)
        if new_no and new_no != master.voucherNo:
            number = assign_voucher_number(db, self.master, vt, values["date"], new_no, exclude_pk=master_id)
            if number.voucherNo != master.voucherNo:
                values.update(voucherNo=number.voucherNo, invoiceNo=number.invoiceNo)
        self._set(master, {**values, "userId": user.userId, "extraDate": datetime.now()})
        if self.supports_draft:
            master.isPosted = bool(getattr(payload, "post", master.isPosted))
        self._delete_details(db, master)
        self.delete_extra(db, master)
        db.flush()
        detail_objs = self._write_details(db, master, details)
        self.write_extra(db, master, payload)
        self._apply_effects(db, master, detail_objs, allocations)
        audit.record(db, "Editing", amount=self.total_of(master), voucher_type_id=master.voucherTypeId,
                     voucher_no=master.voucherNo, user_id=user.userId)
        db.commit()
        return self.get(db, master_id)

    def delete(self, db: Session, master_id: int, user: CurrentUser) -> None:
        loaded = self.get(db, master_id)
        master = loaded.master
        self.before_delete(db, master)
        self.revert(db, master)
        self._delete_details(db, master)
        self.delete_extra(db, master)
        audit.record(db, "Deleting", amount=self.total_of(master), voucher_type_id=master.voucherTypeId,
                     voucher_no=master.voucherNo, user_id=user.userId)
        db.delete(master)
        db.commit()

    def write_extra(self, db: Session, master, payload) -> None:
        """Write secondary detail tables (e.g. bill-wise tax rows). Runs for drafts too."""

    def delete_extra(self, db: Session, master) -> None:
        """Delete what ``write_extra`` wrote."""

    def before_update(self, db: Session, master_id: int) -> None:
        """Hook for edit guards (e.g. a cleared PDC)."""

    def before_delete(self, db: Session, master) -> None:
        """Hook for reference checks (e.g. a sales invoice with returns)."""

    def post(self, db: Session, master_id: int, user: CurrentUser):
        if not self.supports_draft:
            raise BusinessRuleError(f"{self.label}s are posted when saved")
        loaded = self.get(db, master_id)
        master = loaded.master
        if master.isPosted:
            raise BusinessRuleError(f"{self.label} {master.invoiceNo} is already posted")
        ref = self.ref_of(master)
        allocations: AllocationMap = defaultdict(list)
        for row in party_balance.unposted_allocations(db, ref.voucherTypeId, ref.voucherNo):
            is_own = row["voucherTypeId"] == ref.voucherTypeId and row["voucherNo"] == ref.voucherNo
            allocations[row["ledgerId"]].append(Allocation(
                referenceType=row["referenceType"], amount=d(row["debit"]) + d(row["credit"]),
                againstVoucherTypeId=None if is_own else row["voucherTypeId"],
                againstVoucherNo=None if is_own else row["voucherNo"],
                creditPeriod=row.get("creditPeriod") or 0, contractId=row.get("contractId") or None,
            ))
        party_balance.remove_unposted(db, ref.voucherTypeId, ref.voucherNo)
        master.isPosted = True
        db.flush()
        self.apply(db, master, loaded.details, ref, dict(allocations))
        audit.record(db, "Posting", amount=self.total_of(master), voucher_type_id=master.voucherTypeId,
                     voucher_no=master.voucherNo, user_id=user.userId)
        db.commit()
        return self.get(db, master_id)

    def unpost(self, db: Session, master_id: int, user: CurrentUser):
        if not self.supports_draft:
            raise BusinessRuleError(f"{self.label}s cannot be unposted; edit or delete them instead")
        loaded = self.get(db, master_id)
        master = loaded.master
        if not master.isPosted:
            raise BusinessRuleError(f"{self.label} {master.invoiceNo} is not posted")
        ref = self.ref_of(master)
        # Keep the bill allocations as draft allocations so posting again restores them.
        kept = [r for r in db.execute(
            select(party_balance.PartyBalance).where(party_balance._voucher_filter(
                party_balance.PartyBalance, ref.voucherTypeId, ref.voucherNo))).scalars()]
        snapshot = [{c.key: getattr(r, c.key) for c in r.__mapper__.column_attrs if c.key != "partyBalanceId"} for r in kept]
        self.revert(db, master)
        if snapshot:
            db.execute(insert(party_balance.t_tbl_PartyBalance_Unposted), snapshot)
        master.isPosted = False
        audit.record(db, "Unposting", amount=self.total_of(master), voucher_type_id=master.voucherTypeId,
                     voucher_no=master.voucherNo, user_id=user.userId)
        db.commit()
        return self.get(db, master_id)
