"""Financial, party, stock, tax and fleet reports, computed from the posting tables.

Conventions
- Amounts are debit-positive internally; columns show Dr/Cr sides explicitly.
- Asset/liability ledgers carry their balance across years; income/expense ledgers start each financial
  year at zero, and earlier years' net result appears as "Profit & Loss brought forward".
- Stock is valued at weighted average inward cost up to the report date.
- Only posted documents count (drafts never reach tbl_LedgerPosting).
"""
from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.accounting import party_balance, stock
from app.core.config import get_legacy_ids
from app.core.exceptions import BusinessRuleError, NotFound
from app.db import models as m
from app.modules.accounts.service import cash_and_bank_group_ids, group_descendants
from app.shared.deps import FinancialYearCtx
from app.shared.money import ZERO, d, round2

from .export import Col, Report

LP = m.LedgerPosting
INCOME, EXPENSES, ASSETS, LIABILITIES = "Income", "Expenses", "Assets", "Liabilities"


def end_of(day: datetime) -> datetime:
    return datetime(day.year, day.month, day.day) + timedelta(days=1) - timedelta(microseconds=1)


def start_of(day: datetime) -> datetime:
    return datetime(day.year, day.month, day.day)


def company_name(db: Session) -> str:
    return db.scalar(select(m.Company.companyName).order_by(m.Company.companyId)) or ""


def period_text(start: datetime, end: datetime) -> str:
    return f"{start:%d/%m/%Y} to {end:%d/%m/%Y}"


# ------------------------------------------------------------------ chart of accounts helpers
class Chart:
    def __init__(self, db: Session):
        self.groups = {g.accountGroupId: g for g in db.scalars(select(m.AccountGroup))}
        self.ledgers = {l.ledgerId: l for l in db.scalars(select(m.AccountLedger))}

    def root(self, group_id):
        seen, g = set(), self.groups.get(group_id)
        while g is not None and g.groupUnder in self.groups and g.groupUnder not in seen and g.groupUnder != g.accountGroupId:
            seen.add(g.accountGroupId)
            g = self.groups[g.groupUnder]
        return g

    def nature(self, ledger_id) -> str:
        ledger = self.ledgers.get(ledger_id)
        g = self.groups.get(ledger.accountGroupId) if ledger else None
        while g is not None:
            if g.nature:
                return g.nature
            g = self.groups.get(g.groupUnder)
        return ASSETS

    def affects_gp(self, ledger_id) -> bool:
        ledger = self.ledgers.get(ledger_id)
        g = self.groups.get(ledger.accountGroupId) if ledger else None
        while g is not None:
            if g.affectGrossProfit:
                return g.affectGrossProfit.strip().lower() == "yes"
            g = self.groups.get(g.groupUnder)
        return False

    def group_name(self, ledger_id) -> str:
        ledger = self.ledgers.get(ledger_id)
        g = self.groups.get(ledger.accountGroupId) if ledger else None
        return g.accountGroupName if g else ""

    def top_group_name(self, ledger_id) -> str:
        ledger = self.ledgers.get(ledger_id)
        g = self.root(ledger.accountGroupId) if ledger else None
        return g.accountGroupName if g else ""


def _sums(db: Session, *conditions) -> dict[int, tuple[Decimal, Decimal]]:
    rows = db.execute(select(LP.ledgerId, func.coalesce(func.sum(LP.debit), 0), func.coalesce(func.sum(LP.credit), 0))
                      .where(*conditions).group_by(LP.ledgerId))
    return {lid: (d(dr), d(cr)) for lid, dr, cr in rows}


def balances(db: Session, chart: Chart, fy: FinancialYearCtx, upto: datetime) -> dict[int, Decimal]:
    """Debit-positive closing balance per ledger at ``upto``."""
    year_start = start_of(fy.fromDate)
    real = _sums(db, LP.date <= upto)
    nominal = _sums(db, LP.date >= year_start, LP.date <= upto)
    out = {}
    for lid in set(real) | set(nominal):
        source = nominal if chart.nature(lid) in (INCOME, EXPENSES) else real
        dr, cr = source.get(lid, (ZERO, ZERO))
        out[lid] = dr - cr
    return out


def profit_brought_forward(db: Session, chart: Chart, fy: FinancialYearCtx) -> Decimal:
    """Net profit of every period before this financial year (credit-positive)."""
    rows = _sums(db, LP.date < start_of(fy.fromDate))
    return sum((cr - dr for lid, (dr, cr) in rows.items() if chart.nature(lid) in (INCOME, EXPENSES)), ZERO)


# ------------------------------------------------------------------ stock valuation
def stock_valuation(db: Session, upto: datetime, *, godown_id: int | None = None) -> list[dict]:
    sp = m.StockPosting
    conds = [sp.date <= upto]
    if godown_id:
        conds.append(sp.godownId == godown_id)
    rows = db.execute(
        select(sp.productId, func.coalesce(func.sum(sp.inwardQty), 0), func.coalesce(func.sum(sp.outwardQty), 0),
               func.coalesce(func.sum(sp.inwardQty * sp.rate), 0)).where(*conds).group_by(sp.productId))
    products = {p.productId: p for p in db.scalars(select(m.Product))}
    units = dict(db.execute(select(m.Unit.unitId, m.Unit.unitName)).all())
    groups = dict(db.execute(select(m.ProductGroup.groupId, m.ProductGroup.groupName)).all())
    out = []
    for pid, inward, outward, inward_value in rows:
        p = products.get(pid)
        qty = d(inward) - d(outward)
        avg = (d(inward_value) / d(inward)) if d(inward) else ZERO
        out.append({"productId": pid, "productCode": p.productCode if p else "", "productName": p.productName if p else str(pid),
                    "groupName": groups.get(p.groupId, "") if p else "", "unitName": units.get(p.unitId, "") if p else "",
                    "inwardQty": d(inward), "outwardQty": d(outward), "qty": qty, "rate": round2(avg),
                    "value": round2(qty * avg), "reorderLevel": d(p.reorderLevel) if p else ZERO})
    return sorted(out, key=lambda r: r["productName"] or "")


def stock_value(db: Session, upto: datetime) -> Decimal:
    return sum((r["value"] for r in stock_valuation(db, upto)), ZERO)


# ------------------------------------------------------------------ trial balance
def trial_balance(db: Session, fy: FinancialYearCtx, start: datetime, end: datetime, *, groupwise: bool = False) -> Report:
    chart = Chart(db)
    opening = balances(db, chart, fy, start - timedelta(microseconds=1))
    # Opening-balance postings (voucher type 1) dated on the first day belong to the opening column.
    opening_vt = get_legacy_ids().voucher_opening_balance
    first = _sums(db, LP.date >= start, LP.date <= end, LP.voucherTypeId == opening_vt)
    period = _sums(db, LP.date >= start, LP.date <= end, LP.voucherTypeId != opening_vt)
    rows = defaultdict(lambda: {"opening": ZERO, "debit": ZERO, "credit": ZERO})
    for lid, v in opening.items():
        rows[lid]["opening"] += v
    for lid, (dr, cr) in first.items():
        rows[lid]["opening"] += dr - cr
    for lid, (dr, cr) in period.items():
        rows[lid]["debit"] += dr
        rows[lid]["credit"] += cr
    data = []
    for lid, r in rows.items():
        closing = r["opening"] + r["debit"] - r["credit"]
        if not any((r["opening"], r["debit"], r["credit"])):
            continue
        ledger = chart.ledgers.get(lid)
        data.append({"ledgerId": lid, "ledgerName": ledger.ledgerName if ledger else str(lid),
                     "groupName": chart.top_group_name(lid) if groupwise else chart.group_name(lid),
                     "openingDr": max(r["opening"], ZERO), "openingCr": max(-r["opening"], ZERO),
                     "debit": r["debit"], "credit": r["credit"],
                     "closingDr": max(closing, ZERO), "closingCr": max(-closing, ZERO)})
    if groupwise:
        merged = defaultdict(lambda: defaultdict(lambda: ZERO))
        for r in data:
            g = merged[r["groupName"]]
            for k in ("openingDr", "openingCr", "debit", "credit", "closingDr", "closingCr"):
                g[k] += r[k]
        data = []
        for name, g in merged.items():
            op, cl = g["openingDr"] - g["openingCr"], g["closingDr"] - g["closingCr"]
            data.append({"groupName": name, "ledgerName": name, "openingDr": max(op, ZERO), "openingCr": max(-op, ZERO),
                         "debit": g["debit"], "credit": g["credit"], "closingDr": max(cl, ZERO), "closingCr": max(-cl, ZERO)})
    data.sort(key=lambda r: (r["groupName"], r["ledgerName"]))
    keys = ("openingDr", "openingCr", "debit", "credit", "closingDr", "closingCr")
    totals = {k: sum((r[k] for r in data), ZERO) for k in keys}
    cols = [Col("groupName", "Group")] + ([] if groupwise else [Col("ledgerName", "Ledger")]) + [
        Col("openingDr", "Opening Dr", "money"), Col("openingCr", "Opening Cr", "money"), Col("debit", "Debit", "money"),
        Col("credit", "Credit", "money"), Col("closingDr", "Closing Dr", "money"), Col("closingCr", "Closing Cr", "money")]
    diff = totals["closingDr"] - totals["closingCr"]
    summary = {"Difference in opening balances": diff} if diff else {}
    return Report("Trial Balance", cols, data, period_text(start, end), totals, summary, company_name(db))


# ------------------------------------------------------------------ profit and loss
def profit_and_loss_figures(db: Session, fy: FinancialYearCtx, start: datetime, end: datetime) -> dict:
    chart = Chart(db)
    movement = _sums(db, LP.date >= start, LP.date <= end)
    trading_income, trading_expense, indirect_income, indirect_expense = [], [], [], []
    for lid, (dr, cr) in movement.items():
        nature = chart.nature(lid)
        if nature not in (INCOME, EXPENSES):
            continue
        ledger = chart.ledgers.get(lid)
        row = {"ledgerId": lid, "ledgerName": ledger.ledgerName if ledger else str(lid), "groupName": chart.group_name(lid)}
        if nature == INCOME:
            row["amount"] = cr - dr
            (trading_income if chart.affects_gp(lid) else indirect_income).append(row)
        else:
            row["amount"] = dr - cr
            (trading_expense if chart.affects_gp(lid) else indirect_expense).append(row)
    opening_stock = stock_value(db, start - timedelta(microseconds=1))
    closing_stock = stock_value(db, end)
    total = lambda rows: sum((r["amount"] for r in rows), ZERO)  # noqa: E731
    gross = total(trading_income) + closing_stock - total(trading_expense) - opening_stock
    net = gross + total(indirect_income) - total(indirect_expense)
    return {"tradingIncome": trading_income, "tradingExpense": trading_expense, "indirectIncome": indirect_income,
            "indirectExpense": indirect_expense, "openingStock": opening_stock, "closingStock": closing_stock,
            "grossProfit": gross, "netProfit": net}


def profit_and_loss(db: Session, fy: FinancialYearCtx, start: datetime, end: datetime) -> Report:
    f = profit_and_loss_figures(db, fy, start, end)
    rows = []

    def section(title, items, sign=1):
        for r in sorted(items, key=lambda x: (x["groupName"], x["ledgerName"])):
            rows.append({"section": title, "groupName": r["groupName"], "ledgerName": r["ledgerName"], "amount": r["amount"] * sign})

    rows.append({"section": "Trading", "groupName": "", "ledgerName": "Opening stock", "amount": -f["openingStock"]})
    section("Trading", f["tradingIncome"])
    section("Trading", f["tradingExpense"], -1)
    rows.append({"section": "Trading", "groupName": "", "ledgerName": "Closing stock", "amount": f["closingStock"]})
    rows.append({"section": "Trading", "groupName": "", "ledgerName": "Gross profit", "amount": f["grossProfit"]})
    section("Indirect", f["indirectIncome"])
    section("Indirect", f["indirectExpense"], -1)
    cols = [Col("section", "Section"), Col("groupName", "Group"), Col("ledgerName", "Particulars"),
            Col("amount", "Amount (income + / expense -)", "money")]
    label = "Net profit" if f["netProfit"] >= 0 else "Net loss"
    return Report("Profit and Loss", cols, rows, period_text(start, end), {"amount": f["netProfit"]},
                  {"Gross profit": f["grossProfit"], label: abs(f["netProfit"])}, company_name(db))


# ------------------------------------------------------------------ balance sheet
def balance_sheet(db: Session, fy: FinancialYearCtx, as_of: datetime) -> Report:
    chart = Chart(db)
    closing = balances(db, chart, fy, as_of)
    assets, liabilities = [], []
    for lid, bal in closing.items():
        nature = chart.nature(lid)
        if nature in (INCOME, EXPENSES) or not bal:
            continue
        ledger = chart.ledgers.get(lid)
        row = {"groupName": chart.top_group_name(lid), "ledgerName": ledger.ledgerName if ledger else str(lid)}
        if nature == ASSETS:
            assets.append(row | {"amount": bal})
        else:
            liabilities.append(row | {"amount": -bal})
    net = profit_and_loss_figures(db, fy, start_of(fy.fromDate), as_of)["netProfit"]
    brought = profit_brought_forward(db, chart, fy)
    closing_stock = stock_value(db, as_of)
    if closing_stock:
        assets.append({"groupName": "Current Assets", "ledgerName": "Closing stock", "amount": closing_stock})
    if brought:
        liabilities.append({"groupName": "Capital Account", "ledgerName": "Profit & Loss brought forward", "amount": brought})
    liabilities.append({"groupName": "Capital Account", "ledgerName": "Profit & Loss for the period", "amount": net})
    total_assets = sum((r["amount"] for r in assets), ZERO)
    total_liabilities = sum((r["amount"] for r in liabilities), ZERO)
    diff = total_assets - total_liabilities
    if diff:
        target = liabilities if diff > 0 else assets
        target.append({"groupName": "", "ledgerName": "Difference in opening balances", "amount": abs(diff)})
    rows = [r | {"side": "Liabilities"} for r in sorted(liabilities, key=lambda x: (x["groupName"], x["ledgerName"]))] + \
           [r | {"side": "Assets"} for r in sorted(assets, key=lambda x: (x["groupName"], x["ledgerName"]))]
    total = max(total_assets, total_liabilities)
    cols = [Col("side", "Side"), Col("groupName", "Group"), Col("ledgerName", "Particulars"), Col("amount", "Amount", "money")]
    return Report("Balance Sheet", cols, rows, f"As of {as_of:%d/%m/%Y}", {},
                  {"Total assets": total, "Total liabilities": total}, company_name(db))


# ------------------------------------------------------------------ ledger statement, day book, cash book
def _voucher_names(db: Session) -> dict[int, str]:
    return dict(db.execute(select(m.VoucherType.voucherTypeId, m.VoucherType.voucherTypeName)).all())


def ledger_statement(db: Session, ledger_id: int, start: datetime, end: datetime, fy: FinancialYearCtx) -> Report:
    ledger = db.get(m.AccountLedger, ledger_id)
    if ledger is None:
        raise NotFound(f"Ledger {ledger_id} not found")
    chart = Chart(db)
    nominal = chart.nature(ledger_id) in (INCOME, EXPENSES)
    cond = [LP.ledgerId == ledger_id, LP.date < start]
    if nominal:
        cond.append(LP.date >= start_of(fy.fromDate))
    dr, cr = db.execute(select(func.coalesce(func.sum(LP.debit), 0), func.coalesce(func.sum(LP.credit), 0)).where(*cond)).one()
    running = d(dr) - d(cr)
    postings = db.scalars(select(LP).where(LP.ledgerId == ledger_id, LP.date >= start, LP.date <= end)
                          .order_by(LP.date, LP.ledgerPostingId)).all()
    keys = {(p.voucherTypeId, p.voucherNo) for p in postings}
    others: dict[tuple, list[str]] = defaultdict(list)
    if keys:
        vt_ids = {k[0] for k in keys}
        for p in db.scalars(select(LP).where(LP.voucherTypeId.in_(vt_ids), LP.ledgerId != ledger_id)):
            if (p.voucherTypeId, p.voucherNo) in keys:
                name = chart.ledgers[p.ledgerId].ledgerName if p.ledgerId in chart.ledgers else str(p.ledgerId)
                if name not in others[(p.voucherTypeId, p.voucherNo)]:
                    others[(p.voucherTypeId, p.voucherNo)].append(name)
    names = _voucher_names(db)
    rows = [{"date": start, "voucherType": "", "voucherNo": "", "particulars": "Opening balance", "debit": None,
             "credit": None, "balance": abs(running), "side": "Dr" if running >= 0 else "Cr"}]
    total_dr = total_cr = ZERO
    for p in postings:
        running += d(p.debit) - d(p.credit)
        total_dr += d(p.debit)
        total_cr += d(p.credit)
        rows.append({"date": p.date, "voucherType": names.get(p.voucherTypeId, ""), "voucherNo": p.invoiceNo or p.voucherNo,
                     "particulars": ", ".join(others.get((p.voucherTypeId, p.voucherNo), [])) or (p.extra1 or ""),
                     "chequeNo": p.chequeNo or "", "debit": d(p.debit) or None, "credit": d(p.credit) or None,
                     "balance": abs(running), "side": "Dr" if running >= 0 else "Cr"})
    cols = [Col("date", "Date", "date"), Col("voucherType", "Voucher type"), Col("voucherNo", "Voucher no."),
            Col("particulars", "Particulars"), Col("chequeNo", "Cheque no."), Col("debit", "Debit", "money"),
            Col("credit", "Credit", "money"), Col("balance", "Balance", "money"), Col("side", "Dr/Cr")]
    return Report(f"Ledger Statement - {ledger.ledgerName}", cols, rows, period_text(start, end),
                  {"debit": total_dr, "credit": total_cr},
                  {"Closing balance": f"{abs(running):,.2f} {'Dr' if running >= 0 else 'Cr'}"}, company_name(db))


def day_book(db: Session, start: datetime, end: datetime, voucher_type_id: int | None = None) -> Report:
    chart, names = Chart(db), _voucher_names(db)
    # Opening balances are not transactions; the day book lists vouchers only.
    stmt = select(LP).where(LP.date >= start, LP.date <= end,
                            LP.voucherTypeId != get_legacy_ids().voucher_opening_balance)
    if voucher_type_id:
        stmt = stmt.where(LP.voucherTypeId == voucher_type_id)
    rows = []
    for p in db.scalars(stmt.order_by(LP.date, LP.voucherTypeId, LP.voucherNo, LP.ledgerPostingId)):
        ledger = chart.ledgers.get(p.ledgerId)
        rows.append({"date": p.date, "voucherType": names.get(p.voucherTypeId, ""), "voucherNo": p.invoiceNo or p.voucherNo,
                     "ledgerName": ledger.ledgerName if ledger else str(p.ledgerId),
                     "debit": d(p.debit) or None, "credit": d(p.credit) or None})
    cols = [Col("date", "Date", "date"), Col("voucherType", "Voucher type"), Col("voucherNo", "Voucher no."),
            Col("ledgerName", "Ledger"), Col("debit", "Debit", "money"), Col("credit", "Credit", "money")]
    totals = {"debit": sum((r["debit"] or ZERO for r in rows), ZERO), "credit": sum((r["credit"] or ZERO for r in rows), ZERO)}
    return Report("Day Book", cols, rows, period_text(start, end), totals, company=company_name(db))


def cash_book(db: Session, ledger_id: int | None, start: datetime, end: datetime, fy: FinancialYearCtx) -> Report:
    allowed = cash_and_bank_group_ids(db)
    ledger_id = ledger_id or get_legacy_ids().ledger_cash
    ledger = db.get(m.AccountLedger, ledger_id)
    if ledger is None or ledger.accountGroupId not in allowed:
        raise BusinessRuleError("Choose a cash or bank ledger")
    report = ledger_statement(db, ledger_id, start, end, fy)
    report.title = f"{'Bank' if 'bank' in (ledger.ledgerName or '').lower() or ledger.accountGroupId != get_legacy_ids().group_cash_in_hand else 'Cash'} Book - {ledger.ledgerName}"
    return report


# ------------------------------------------------------------------ outstanding and ageing
def _party_ledgers(db: Session, kind: str):
    ids = get_legacy_ids()
    root = ids.group_sundry_debtors if kind == "debtors" else ids.group_sundry_creditors
    return db.scalars(select(m.AccountLedger).where(m.AccountLedger.accountGroupId.in_(group_descendants(db, root)))
                      .order_by(m.AccountLedger.ledgerName)).all()


def outstanding(db: Session, kind: str, as_of: datetime, *, bill_wise: bool = False) -> Report:
    sign = 1 if kind == "debtors" else -1
    rows = []
    for party in _party_ledgers(db, kind):
        bal = d(db.scalar(select(func.coalesce(func.sum(LP.debit), 0) - func.coalesce(func.sum(LP.credit), 0))
                          .where(LP.ledgerId == party.ledgerId, LP.date <= as_of))) * sign
        if bill_wise:
            for b in party_balance.open_bills(db, party.ledgerId, as_of=as_of):
                rows.append({"ledgerName": party.ledgerName, "invoiceNo": b.invoiceNo or b.voucherNo,
                             "voucherType": b.voucherTypeName, "date": b.date, "dueDate": b.dueDate,
                             "amount": b.balance * sign, "mobile": party.mobile})
        elif bal:
            rows.append({"ledgerName": party.ledgerName, "mobile": party.mobile, "creditLimit": d(party.creditLimit) or None,
                         "amount": bal})
    title = "Debtors Outstanding" if kind == "debtors" else "Creditors Outstanding"
    if bill_wise:
        cols = [Col("ledgerName", "Party"), Col("invoiceNo", "Bill no."), Col("voucherType", "Type"), Col("date", "Bill date", "date"),
                Col("dueDate", "Due date", "date"), Col("amount", "Pending", "money")]
    else:
        cols = [Col("ledgerName", "Party"), Col("mobile", "Mobile"), Col("creditLimit", "Credit limit", "money"),
                Col("amount", "Balance", "money")]
    return Report(title, cols, rows, f"As of {as_of:%d/%m/%Y}", {"amount": sum((r["amount"] for r in rows), ZERO)},
                  company=company_name(db))


BUCKETS = [(0, 30, "days0to30"), (31, 60, "days31to60"), (61, 90, "days61to90"), (91, 120, "days91to120"), (121, None, "over120")]


def ageing(db: Session, kind: str, as_of: datetime, *, basis: str = "due") -> Report:
    sign = 1 if kind == "debtors" else -1
    rows = []
    for party in _party_ledgers(db, kind):
        row = {"ledgerName": party.ledgerName, **{key: ZERO for *_, key in BUCKETS}, "notDue": ZERO, "total": ZERO}
        for b in party_balance.open_bills(db, party.ledgerId, as_of=as_of):
            amount = b.balance * sign
            ref = (b.dueDate if basis == "due" else b.date) or b.date or as_of
            days = (start_of(as_of) - start_of(ref)).days
            if days < 0:
                row["notDue"] += amount
            else:
                for low, high, key in BUCKETS:
                    if days >= low and (high is None or days <= high):
                        row[key] += amount
                        break
            row["total"] += amount
        if row["total"]:
            rows.append(row)
    cols = [Col("ledgerName", "Party"), Col("notDue", "Not yet due", "money"), Col("days0to30", "0-30", "money"),
            Col("days31to60", "31-60", "money"), Col("days61to90", "61-90", "money"), Col("days91to120", "91-120", "money"),
            Col("over120", "Over 120", "money"), Col("total", "Total", "money")]
    totals = {c.key: sum((r[c.key] for r in rows), ZERO) for c in cols[1:]}
    title = f"{'Receivables' if kind == 'debtors' else 'Payables'} Ageing ({'due date' if basis == 'due' else 'bill date'})"
    return Report(title, cols, rows, f"As of {as_of:%d/%m/%Y}", totals, company=company_name(db))


# ------------------------------------------------------------------ stock
def stock_summary(db: Session, as_of: datetime, godown_id: int | None = None) -> Report:
    rows = stock_valuation(db, as_of, godown_id=godown_id)
    cols = [Col("productCode", "Code"), Col("productName", "Product"), Col("groupName", "Group"), Col("unitName", "Unit"),
            Col("inwardQty", "In", "number"), Col("outwardQty", "Out", "number"), Col("qty", "On hand", "number"),
            Col("rate", "Avg cost", "money"), Col("value", "Value", "money")]
    return Report("Stock Summary", cols, rows, f"As of {as_of:%d/%m/%Y}", {"value": sum((r["value"] for r in rows), ZERO)},
                  company=company_name(db))


def stock_ledger(db: Session, product_id: int, start: datetime, end: datetime) -> Report:
    product = db.get(m.Product, product_id)
    if product is None:
        raise NotFound(f"Product {product_id} not found")
    sp, names = m.StockPosting, _voucher_names(db)
    opening = stock.on_hand(db, product_id, upto=start - timedelta(microseconds=1))
    godowns = dict(db.execute(select(m.Godown.godownId, m.Godown.godownName)).all())
    rows = [{"date": start, "voucherType": "", "voucherNo": "", "godown": "", "particulars": "Opening",
             "inward": None, "outward": None, "balance": opening}]
    balance = opening
    for p in db.scalars(select(sp).where(sp.productId == product_id, sp.date >= start, sp.date <= end)
                        .order_by(sp.date, sp.stockPostingId)):
        balance += d(p.inwardQty) - d(p.outwardQty)
        rows.append({"date": p.date, "voucherType": names.get(p.voucherTypeId, ""), "voucherNo": p.invoiceNo or p.voucherNo,
                     "godown": godowns.get(p.godownId, ""), "particulars": "", "inward": d(p.inwardQty) or None,
                     "outward": d(p.outwardQty) or None, "rate": d(p.rate), "balance": balance})
    cols = [Col("date", "Date", "date"), Col("voucherType", "Voucher type"), Col("voucherNo", "Voucher no."),
            Col("godown", "Godown"), Col("inward", "In", "number"), Col("outward", "Out", "number"),
            Col("rate", "Rate", "money"), Col("balance", "Balance", "number")]
    return Report(f"Stock Ledger - {product.productName}", cols, rows, period_text(start, end), company=company_name(db))


# ------------------------------------------------------------------ VAT
def vat_report(db: Session, start: datetime, end: datetime) -> Report:
    posted = lambda col: or_(col.is_(None), col.is_(True))  # noqa: E731
    taxes = {t.taxId: t for t in db.scalars(select(m.Tax))}
    rows = defaultdict(lambda: {"salesTaxable": ZERO, "outputVat": ZERO, "returnTaxable": ZERO, "returnVat": ZERO,
                                "purchaseTaxable": ZERO, "inputVat": ZERO})
    sm, sd = m.SalesMaster, m.SalesDetails
    for tax_id, net, tax in db.execute(
            select(sd.taxId, func.sum(sd.netAmount), func.sum(sd.taxAmount)).join(sm, sm.salesMasterId == sd.salesMasterId)
            .where(sm.date >= start, sm.date <= end, posted(sm.isPosted), sd.taxAmount > 0).group_by(sd.taxId)):
        rows[tax_id]["salesTaxable"] += d(net)
        rows[tax_id]["outputVat"] += d(tax)
    rm, rd = m.SalesReturnMaster, m.SalesReturnDetails
    for tax_id, net, tax in db.execute(
            select(rd.taxId, func.sum(rd.netAmount), func.sum(rd.taxAmount)).join(rm, rm.salesReturnMasterId == rd.salesReturnMasterId)
            .where(rm.date >= start, rm.date <= end, posted(rm.isPosted), rd.taxAmount > 0).group_by(rd.taxId)):
        rows[tax_id]["returnTaxable"] += d(net)
        rows[tax_id]["returnVat"] += d(tax)
    pm, pd = m.PurchaseMaster, m.PurchaseDetails
    for tax_id, gross, tax in db.execute(
            select(pd.taxId, func.sum(pd.grossAmount), func.sum(pd.taxAmount)).join(pm, pm.purchaseMasterId == pd.purchaseMasterId)
            .where(pm.date >= start, pm.date <= end, posted(pm.isPosted), pd.taxAmount > 0).group_by(pd.taxId)):
        rows[tax_id]["purchaseTaxable"] += d(gross)
        rows[tax_id]["inputVat"] += d(tax)
    data = []
    for tax_id, r in rows.items():
        t = taxes.get(tax_id)
        net = r["outputVat"] - r["returnVat"] - r["inputVat"]
        data.append({"taxName": t.taxName if t else str(tax_id), "rate": d(t.rate) if t else None, **r, "netVat": net})
    cols = [Col("taxName", "Tax"), Col("rate", "Rate %", "number"), Col("salesTaxable", "Taxable sales", "money"),
            Col("outputVat", "Output VAT", "money"), Col("returnTaxable", "Taxable returns", "money"),
            Col("returnVat", "VAT on returns", "money"), Col("purchaseTaxable", "Taxable purchases", "money"),
            Col("inputVat", "Input VAT", "money"), Col("netVat", "Net VAT payable", "money")]
    totals = {c.key: sum((r[c.key] for r in data), ZERO) for c in cols[2:]}
    return Report("VAT Report", cols, data, period_text(start, end), totals,
                  {"Net VAT payable": totals.get("netVat", ZERO)}, company_name(db))


# ------------------------------------------------------------------ registers
def sales_register(db: Session, start: datetime, end: datetime, *, voucher_type_id: int | None = None,
                   ledger_id: int | None = None, posted: bool | None = None) -> Report:
    s = m.SalesMaster
    stmt = select(s).where(s.date >= start, s.date <= end)
    if voucher_type_id:
        stmt = stmt.where(s.voucherTypeId == voucher_type_id)
    if ledger_id:
        stmt = stmt.where(s.ledgerId == ledger_id)
    if posted is not None:
        stmt = stmt.where(s.isPosted == posted)
    names = _voucher_names(db)
    ledgers = dict(db.execute(select(m.AccountLedger.ledgerId, m.AccountLedger.ledgerName)).all())
    rows = [{"date": r.date, "invoiceNo": r.invoiceNo, "voucherType": names.get(r.voucherTypeId, ""),
             "party": ledgers.get(r.ledgerId, r.customerName), "contractRefNo": r.contractRefNo or "",
             "totalAmount": d(r.totalAmount), "taxAmount": d(r.taxAmount), "discount": d(r.billDiscount),
             "grandTotal": d(r.grandTotal), "status": "Posted" if r.isPosted is not False else "Draft"}
            for r in db.scalars(stmt.order_by(s.date, s.salesMasterId))]
    cols = [Col("date", "Date", "date"), Col("invoiceNo", "Invoice"), Col("voucherType", "Type"), Col("party", "Customer"),
            Col("contractRefNo", "Contract"), Col("totalAmount", "Net", "money"), Col("taxAmount", "VAT", "money"),
            Col("discount", "Discount", "money"), Col("grandTotal", "Total", "money"), Col("status", "Status")]
    totals = {k: sum((r[k] for r in rows), ZERO) for k in ("totalAmount", "taxAmount", "discount", "grandTotal")}
    return Report("Sales Register", cols, rows, period_text(start, end), totals, company=company_name(db))


def purchase_register(db: Session, start: datetime, end: datetime, *, ledger_id: int | None = None,
                      posted: bool | None = None) -> Report:
    p = m.PurchaseMaster
    stmt = select(p).where(p.date >= start, p.date <= end)
    if ledger_id:
        stmt = stmt.where(p.ledgerId == ledger_id)
    if posted is not None:
        stmt = stmt.where(p.isPosted == posted)
    ledgers = dict(db.execute(select(m.AccountLedger.ledgerId, m.AccountLedger.ledgerName)).all())
    rows = [{"date": r.date, "invoiceNo": r.invoiceNo, "vendorInvoiceNo": r.vendorInvoiceNo or "",
             "party": ledgers.get(r.ledgerId, ""), "totalAmount": d(r.totalAmount), "taxAmount": d(r.totalTax),
             "discount": d(r.billDiscount), "grandTotal": d(r.grandTotal),
             "status": "Posted" if r.isPosted is not False else "Draft"}
            for r in db.scalars(stmt.order_by(p.date, p.purchaseMasterId))]
    cols = [Col("date", "Date", "date"), Col("invoiceNo", "Voucher"), Col("vendorInvoiceNo", "Supplier invoice"),
            Col("party", "Supplier"), Col("totalAmount", "Net", "money"), Col("taxAmount", "VAT", "money"),
            Col("discount", "Discount", "money"), Col("grandTotal", "Total", "money"), Col("status", "Status")]
    totals = {k: sum((r[k] for r in rows), ZERO) for k in ("totalAmount", "taxAmount", "discount", "grandTotal")}
    return Report("Purchase Register", cols, rows, period_text(start, end), totals, company=company_name(db))


# ------------------------------------------------------------------ fleet
def active_contracts(db: Session, as_of: datetime) -> Report:
    c, a, v = m.VtContractMaster.__table__, m.VtContractVehicleMaster.__table__, m.VtVehVehicleMaster.__table__
    ids = get_legacy_ids()
    stmt = (select(c.c.ContractId, c.c.ContractRefNo, c.c.CustomerName, c.c.ContractStartDate, c.c.ContractExpectedEndDate,
                   c.c.Rate, c.c.PaymentType, v.c.PlateNo, a.c.DatetimeOut, a.c.KmOut)
            .select_from(c.join(a, and_(a.c.ContractId == c.c.ContractId, a.c.DatetimeIn.is_(None)), isouter=True)
                         .join(v, v.c.VehicleId == a.c.VehicleId, isouter=True))
            .where(c.c.Status == ids.contract_status_open, c.c.ContractStartDate <= as_of)
            .order_by(c.c.ContractExpectedEndDate))
    kinds = {1: "Daily", 2: "Weekly", 3: "Monthly"}
    rows = []
    for r in db.execute(stmt).mappings():
        overdue = r["ContractExpectedEndDate"] and r["ContractExpectedEndDate"] < as_of
        rows.append({"contractRefNo": r["ContractRefNo"], "customer": r["CustomerName"], "vehicle": r["PlateNo"],
                     "type": kinds.get(r["PaymentType"], str(r["PaymentType"])), "start": r["ContractStartDate"],
                     "expectedEnd": r["ContractExpectedEndDate"], "rate": d(r["Rate"]), "kmOut": r["KmOut"],
                     "status": "Overdue" if overdue else "On rent"})
    cols = [Col("contractRefNo", "Agreement"), Col("customer", "Customer"), Col("vehicle", "Vehicle"), Col("type", "Type"),
            Col("start", "Start", "datetime"), Col("expectedEnd", "Expected return", "datetime"), Col("rate", "Rate", "money"),
            Col("kmOut", "Km out", "number"), Col("status", "Status")]
    return Report("Active Contracts", cols, rows, f"As of {as_of:%d/%m/%Y %H:%M}",
                  summary={"Vehicles on rent": len(rows), "Overdue": sum(1 for r in rows if r["status"] == "Overdue")},
                  company=company_name(db))


def vehicle_utilisation(db: Session, start: datetime, end: datetime) -> Report:
    a, v = m.VtContractVehicleMaster.__table__, m.VtVehVehicleMaster.__table__
    span = (end - start).total_seconds()
    vehicles = {r.VehicleId: r for r in db.execute(select(v.c.VehicleId, v.c.PlateNo, v.c.VHType))}
    rented = defaultdict(float)
    for row in db.execute(select(a.c.VehicleId, a.c.DatetimeOut, a.c.DatetimeIn).where(
            a.c.DatetimeOut <= end, or_(a.c.DatetimeIn.is_(None), a.c.DatetimeIn >= start))):
        out, back = max(row.DatetimeOut, start), min(row.DatetimeIn or end, end)
        rented[row.VehicleId] += max((back - out).total_seconds(), 0)
    rows = []
    for vid, veh in vehicles.items():
        seconds = min(rented.get(vid, 0.0), span)
        rows.append({"vehicle": veh.PlateNo, "fleetNo": veh.VHType, "daysRented": Decimal(seconds / 86400).quantize(Decimal("0.1")),
                     "utilisation": Decimal(100 * seconds / span if span else 0).quantize(Decimal("0.1"))})
    rows.sort(key=lambda r: -r["utilisation"])
    cols = [Col("vehicle", "Vehicle"), Col("fleetNo", "Fleet no."), Col("daysRented", "Days on rent", "number"),
            Col("utilisation", "Utilisation %", "number")]
    avg = sum((r["utilisation"] for r in rows), ZERO) / len(rows) if rows else ZERO
    return Report("Vehicle Utilisation", cols, rows, period_text(start, end),
                  summary={"Average utilisation %": round2(avg)}, company=company_name(db))


