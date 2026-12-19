"""Vehicle finance, fixed assets and depreciation, prepayments, budgets and vehicle services.

Automatic postings (depreciation, prepayment amortisation, disposals) use the default Journal Voucher
type with their own voucher numbers (DEP<id>, PP<id>, FAD<id>), so they appear in the day book and
ledgers like any journal and can be reversed by deleting the run.
"""
from calendar import monthrange
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import delete, func, insert, select, update

from app.accounting import ledger as gl
from app.accounting.ledger import VoucherRef, cr, dr
from app.accounting.voucher_types import TypeOfVoucher, default_voucher_type_id
from app.core.exceptions import BusinessRuleError, Conflict, NotFound
from app.db import models as m
from app.modules.accounts.service import assert_cash_or_bank, get_ledger
from app.shared.deps import CurrentUser, financial_year_for_date
from app.shared.money import ZERO, d, q

CENT = Decimal("0.01")


def money(value) -> Decimal:
    return Decimal(value or 0).quantize(CENT, rounding=ROUND_HALF_UP)


def month_start(value: datetime) -> datetime:
    return datetime(value.year, value.month, 1)


def month_end(value: datetime) -> datetime:
    return month_start(value) + timedelta(days=monthrange(value.year, value.month)[1]) - timedelta(seconds=1)


def add_months(value: datetime, months: int) -> datetime:
    total = value.month - 1 + months
    year, month = value.year + total // 12, total % 12 + 1
    return value.replace(year=year, month=month, day=min(value.day, monthrange(year, month)[1]))


def months_between(start: datetime, end: datetime) -> int:
    return (end.year - start.year) * 12 + end.month - start.month + 1


def split_evenly(total: Decimal, parts: int) -> list[Decimal]:
    """Equal instalments; the last one absorbs the rounding."""
    each = money(total / parts)
    return [each] * (parts - 1) + [money(total) - each * (parts - 1)]


def journal_ref(db, prefix: str, number: int, on: datetime) -> VoucherRef:
    vt = default_voucher_type_id(db, TypeOfVoucher.JOURNAL)
    fy = financial_year_for_date(db, on)
    no = f"{prefix}{number}"
    return VoucherRef(vt, no, no, on, fy.financialYearId)


# ------------------------------------------------------------------ vehicle finance
def finance_out(db, header: m.FinanceHeader) -> dict:
    out = {c.key: getattr(header, c.key) for c in header.__mapper__.column_attrs}
    out["installments"] = [{c.key: getattr(x, c.key) for c in x.__mapper__.column_attrs} for x in db.scalars(
        select(m.FinanceDetail).where(m.FinanceDetail.financeHeaderId == header.financeHeaderId).order_by(m.FinanceDetail.EMIno))]
    led = db.get(m.AccountLedger, header.ledgerId) if header.ledgerId else None
    out["ledgerName"] = led.ledgerName if led else None
    return out


def create_finance(db, body, user: CurrentUser) -> m.FinanceHeader:
    get_ledger(db, body.ledgerId)
    assert_cash_or_bank(db, body.bankId)
    if body.loanAmount > body.purchasedAmount:
        raise BusinessRuleError("The loan cannot be larger than the purchase amount")
    if body.purchaseMasterId and db.get(m.PurchaseMaster, body.purchaseMasterId) is None:
        raise NotFound(f"Purchase invoice {body.purchaseMasterId} not found")
    number = body.financeNo or f"FIN{int(db.scalar(select(func.coalesce(func.max(m.FinanceHeader.financeHeaderId), 0))) or 0) + 1}"
    if db.scalar(select(m.FinanceHeader.financeHeaderId).where(m.FinanceHeader.financeNo == number)):
        raise Conflict(f"Finance number {number} already exists")
    amounts = split_evenly(d(body.loanAmount), body.noOfInstallments)
    header = m.FinanceHeader(
        financeNo=number, docDate=body.docDate, purchaseMasterId=body.purchaseMasterId or 0, purchaseDetailId=0,
        assetID=body.assetId or body.vehicleId or 0, ledgerId=body.ledgerId, purchasedAmount=q(body.purchasedAmount),
        loanAmount=q(body.loanAmount), monthlyAmount=amounts[0], NoOfInstallments=body.noOfInstallments, bankId=body.bankId,
        chequeNoFrom=body.chequeNoFrom or "", chequeDateFrom=body.firstEmiDate, createdBy=user.userId,
        createdDate=datetime.now(), narration=body.narration or "", isPosted=False)
    db.add(header)
    db.flush()
    start_no = int(body.chequeNoFrom) if (body.chequeNoFrom or "").isdigit() else None
    width = len(body.chequeNoFrom or "")
    for i, amount in enumerate(amounts):
        cheque = str(start_no + i).zfill(width) if start_no is not None else (body.chequeNoFrom or "")
        db.add(m.FinanceDetail(financeHeaderId=header.financeHeaderId, EMIno=i + 1, PDCId=0, bankId=body.bankId,
                               EMIamount=amount, chequeNo=cheque, EMIDate=add_months(body.firstEmiDate, i), isPaid=False,
                               createdBy=user.userId, createdDate=datetime.now()))
    db.commit()
    return header


def finalize_finance(db, header_id: int, user: CurrentUser, fy) -> m.FinanceHeader:
    """Issue one post-dated cheque (PDC payable) per instalment to the finance company."""
    from app.modules.vouchers.schemas import PdcIn
    from app.modules.vouchers.services import pdc_payable
    header = db.get(m.FinanceHeader, header_id)
    if header is None:
        raise NotFound(f"Finance {header_id} not found")
    if header.isPosted:
        raise Conflict("The finance schedule is already finalised")
    vt = default_voucher_type_id(db, TypeOfVoucher.PDC_PAYABLE)
    for emi in db.scalars(select(m.FinanceDetail).where(m.FinanceDetail.financeHeaderId == header_id).order_by(m.FinanceDetail.EMIno)):
        loaded = pdc_payable.create(db, PdcIn(
            voucherTypeId=vt, date=header.docDate, ledgerId=header.ledgerId, bankId=emi.bankId, amount=emi.EMIamount,
            chequeNo=emi.chequeNo or f"{header.financeNo}-{emi.EMIno}", chequeDate=emi.EMIDate,
            narration=f"{header.financeNo} EMI {emi.EMIno}"), user, financial_year_for_date(db, header.docDate))
        emi = db.get(m.FinanceDetail, emi.financeDetailId)
        emi.PDCId = loaded.master.pdcPayableMasterId
    header = db.get(m.FinanceHeader, header_id)
    header.isPosted = True
    db.commit()
    return header


def delete_finance(db, header_id: int) -> None:
    header = db.get(m.FinanceHeader, header_id)
    if header is None:
        raise NotFound(f"Finance {header_id} not found")
    if header.isPosted:
        raise Conflict("Finalised schedules have cheques issued; delete those PDCs first")
    db.execute(delete(m.FinanceDetail).where(m.FinanceDetail.financeHeaderId == header_id))
    db.delete(header)
    db.commit()


# ------------------------------------------------------------------ fixed assets
def asset_out(db, asset: m.FixedAssetMaster) -> dict:
    out = {c.key: getattr(asset, c.key) for c in asset.__mapper__.column_attrs}
    sched = db.scalar(select(m.FixedAssetDeprSchedule).where(m.FixedAssetDeprSchedule.fixedAssetId == asset.fixedAssetId))
    out["schedule"] = {c.key: getattr(sched, c.key) for c in sched.__mapper__.column_attrs} if sched else None
    if sched:
        out["accumulatedDepreciation"] = money(d(sched.totalAmount) - d(sched.balanceAmount))
        out["bookValue"] = money(sched.balanceAmount)
    return out


def _category(db, category_id) -> m.FixedAssetCategory:
    cat = db.get(m.FixedAssetCategory, category_id)
    if cat is None:
        raise NotFound(f"Fixed asset category {category_id} not found")
    return cat


def period_key(value: datetime) -> int:
    """tbl_fixedAssetDepreciationHeader.generatedMonth / tbl_Prepayments.generatedMonth are numbers: yyyymm."""
    return value.year * 100 + value.month


def residual_of(sched) -> Decimal:
    """No column holds the residual value, so it is what the monthly charge leaves after the full period."""
    months = months_between(sched.periodFrom, sched.periodTo)
    return money(d(sched.totalAmount) - d(sched.deprAmount) * months)


def set_schedule(db, asset_id: int, body) -> m.FixedAssetDeprSchedule:
    asset = db.get(m.FixedAssetMaster, asset_id)
    if asset is None:
        raise NotFound(f"Fixed asset {asset_id} not found")
    cat = _category(db, asset.fixedAssetCategory)
    existing = db.scalar(select(m.FixedAssetDeprSchedule).where(m.FixedAssetDeprSchedule.fixedAssetId == asset_id))
    if existing is not None and d(existing.balanceAmount) != d(existing.totalAmount):
        raise Conflict("Depreciation has already been charged on this asset")
    if body.residualValue >= body.cost:
        raise BusinessRuleError("The residual value must be below the cost")
    months = body.months or int(asset.fixedAssetDeprPeriod or cat.faDeprPeriod or 0)
    if months <= 0:
        raise BusinessRuleError("Give the depreciation period in months")
    start = month_start(body.periodFrom)
    sched = existing or m.FixedAssetDeprSchedule(fixedAssetId=asset_id, voucherNo="", voucherTypeId=0)
    sched.deprLedgerId, sched.accDeprLedgerId = cat.deprLedgerId, cat.accDeprLedgerId
    sched.periodFrom, sched.periodTo = start, month_end(add_months(start, months - 1))
    sched.totalAmount = money(body.cost)
    sched.deprAmount = ((d(body.cost) - d(body.residualValue)) / months).quantize(Decimal("0.0001"))
    sched.balanceAmount, sched.createdDate = money(body.cost), datetime.now()
    db.add(sched)
    db.commit()
    return sched


def _dep_ref(db, header) -> VoucherRef:
    return journal_ref(db, "DEP", header.depreciationHeader, header.date)


def run_depreciation(db, month: datetime, user: CurrentUser) -> dict:
    """One tbl_fixedAssetDepreciationHeader per asset per month (the legacy layout), each its own journal."""
    start, end = month_start(month), month_end(month)
    hdr, key = m.FixedAssetDepreciationHeader, period_key(month)
    if db.scalar(select(hdr.depreciationHeader).where(hdr.generatedMonth == key).limit(1)):
        raise Conflict(f"Depreciation for {start:%B %Y} has already been run")
    fy = financial_year_for_date(db, end)
    total, count = ZERO, 0
    for sched in db.scalars(select(m.FixedAssetDeprSchedule).where(
            m.FixedAssetDeprSchedule.periodFrom <= end, m.FixedAssetDeprSchedule.periodTo >= start)):
        asset = db.get(m.FixedAssetMaster, sched.fixedAssetId)
        if asset is None or asset.isActive is False:
            continue
        left = d(sched.balanceAmount) - residual_of(sched)
        amount = money(left if sched.periodTo <= end else min(money(sched.deprAmount), left))
        if amount <= 0:
            continue
        header = hdr(depreciationSchedule=sched.depreciationSchedule, date=end, totalAmount=amount,
                     narration=f"Depreciation {start:%B %Y} {asset.fixedAssetCode}", generatedMonth=key,
                     financialYear=fy.financialYearId)
        db.add(header)
        db.flush()
        for ledger_id, debit, credit in ((sched.deprLedgerId, amount, ZERO), (sched.accDeprLedgerId, ZERO, amount)):
            db.add(m.FixedAssetDepreciationDetail(depreciationHeader=header.depreciationHeader, ledgerId=ledger_id,
                                                  debit=debit, credit=credit, exchangeRateId=1,
                                                  Vehicle=asset.fixedAssetVehicleId or 0, extraDate=datetime.now()))
        gl.post(db, _dep_ref(db, header), [dr(sched.deprLedgerId, amount, narration=header.narration),
                                           cr(sched.accDeprLedgerId, amount, narration=header.narration)])
        sched.balanceAmount = money(d(sched.balanceAmount) - amount)
        total, count = total + amount, count + 1
    if not count:
        raise BusinessRuleError(f"No depreciation is due for {start:%B %Y}")
    db.commit()
    return {"month": start, "generatedMonth": key, "totalAmount": total, "assets": count}


def depreciation_runs(db) -> list[dict]:
    hdr = m.FixedAssetDepreciationHeader
    rows = db.execute(select(hdr.generatedMonth, func.count(), func.sum(hdr.totalAmount))
                      .group_by(hdr.generatedMonth).order_by(hdr.generatedMonth.desc()))
    return [{"generatedMonth": k, "assets": n, "totalAmount": money(t)} for k, n, t in rows]


def delete_depreciation(db, month: datetime) -> int:
    hdr, key = m.FixedAssetDepreciationHeader, period_key(month)
    if key != db.scalar(select(func.max(hdr.generatedMonth))):
        raise Conflict("Only the latest depreciation month can be deleted")
    headers = db.scalars(select(hdr).where(hdr.generatedMonth == key)).all()
    for header in headers:
        sched = db.get(m.FixedAssetDeprSchedule, header.depreciationSchedule)
        if sched is not None:
            sched.balanceAmount = money(d(sched.balanceAmount) + d(header.totalAmount))
        ref = _dep_ref(db, header)
        gl.remove(db, ref.voucherTypeId, ref.voucherNo)
        db.execute(delete(m.FixedAssetDepreciationDetail).where(
            m.FixedAssetDepreciationDetail.depreciationHeader == header.depreciationHeader))
        db.delete(header)
    db.commit()
    return len(headers)


def dispose_asset(db, asset_id: int, body, user: CurrentUser) -> dict:
    asset = db.get(m.FixedAssetMaster, asset_id)
    if asset is None:
        raise NotFound(f"Fixed asset {asset_id} not found")
    if asset.isActive is False:
        raise Conflict("The asset is already disposed")
    cat = _category(db, asset.fixedAssetCategory)
    sched = db.scalar(select(m.FixedAssetDeprSchedule).where(m.FixedAssetDeprSchedule.fixedAssetId == asset_id))
    if sched is None:
        raise BusinessRuleError("The asset has no cost recorded; set its depreciation schedule first")
    get_ledger(db, body.receivedLedgerId)
    cost, book = d(sched.totalAmount), d(sched.balanceAmount)
    accumulated = cost - book
    result = d(body.sellingPrice) - book
    row = m.FixedAssetDisposalDetails(
        FixedAssetId=asset_id, DisposalType=body.disposalType, SellingTo=str(body.receivedLedgerId),
        SellingPrice=money(body.sellingPrice), SellingDate=body.date, AccDepreciation=money(accumulated), BookValue=money(cost),
        PendingDepreciation=money(book), NetBookValue=money(book), NetProfitOrLoss=money(result), CreatedDate=datetime.now(),
        CreatedBy=user.userId)
    db.add(row)
    db.flush()
    entries = [cr(cat.assetLedgerId, cost)]
    if accumulated:
        entries.append(dr(cat.accDeprLedgerId, accumulated))
    if body.sellingPrice:
        entries.append(dr(body.receivedLedgerId, body.sellingPrice))
    if result > 0:
        entries.append(cr(cat.gainOnDisposalLedgerId, result))
    elif result < 0:
        entries.append(dr(cat.lossOnDisposalLedgerId or cat.scrapOnDisposalLedgerId, -result))
    gl.post(db, journal_ref(db, "FAD", row.DisposalId, body.date), entries)
    asset.isActive = False
    sched.balanceAmount = ZERO
    db.commit()
    return {"disposalId": row.DisposalId, "bookValue": money(book), "sellingPrice": money(body.sellingPrice),
            "profitOrLoss": money(result)}


# ------------------------------------------------------------------ prepayments
def create_prepayment(db, body) -> m.PrepaymentSchedule:
    get_ledger(db, body.prepaymentLedgerId)
    get_ledger(db, body.expenseLedgerId)
    if body.periodTo < body.periodFrom:
        raise BusinessRuleError("periodTo is before periodFrom")
    row = m.PrepaymentSchedule(voucherNo=body.reference or "", voucherTypeId=0, prepaymentLedger=body.prepaymentLedgerId,
                               expenseLedger=body.expenseLedgerId, periodFrom=month_start(body.periodFrom),
                               periodTo=month_end(body.periodTo), prepaidAmount=money(body.amount),
                               narration=body.narration or "", createdDate=datetime.now())
    db.add(row)
    db.commit()
    return row


def prepayment_out(db, row: m.PrepaymentSchedule) -> dict:
    done = d(db.scalar(select(func.coalesce(func.sum(m.Prepayments.generatedAmount), 0)).where(
        m.Prepayments.prepaymentSchedule == row.prepaymentSchedule)))
    return {**{c.key: getattr(row, c.key) for c in row.__mapper__.column_attrs},
            "months": months_between(row.periodFrom, row.periodTo), "amortised": done,
            "remaining": money(d(row.prepaidAmount) - done)}


def run_prepayments(db, month: datetime) -> dict:
    start, end = month_start(month), month_end(month)
    fy = financial_year_for_date(db, end)
    created = []
    for sched in db.scalars(select(m.PrepaymentSchedule).where(m.PrepaymentSchedule.periodFrom <= end,
                                                               m.PrepaymentSchedule.periodTo >= start)):
        if db.scalar(select(m.Prepayments.prepayment).where(m.Prepayments.prepaymentSchedule == sched.prepaymentSchedule,
                                                            m.Prepayments.generatedMonth == period_key(start))):
            continue
        months = months_between(sched.periodFrom, sched.periodTo)
        index = months_between(sched.periodFrom, start) - 1
        amount = split_evenly(d(sched.prepaidAmount), months)[index]
        row = m.Prepayments(voucherTypeId=0, voucherNo="", prepaymentSchedule=sched.prepaymentSchedule, generatedAmount=amount,
                            generatedMonth=period_key(start), financialYear=fy.financialYearId, createdDate=datetime.now())
        db.add(row)
        db.flush()
        ref = journal_ref(db, "PP", row.prepayment, end)
        row.voucherTypeId, row.voucherNo = ref.voucherTypeId, ref.voucherNo
        gl.post(db, ref, [dr(sched.expenseLedger, amount, narration=sched.narration or ""),
                          cr(sched.prepaymentLedger, amount)])
        created.append({"prepayment": row.prepayment, "schedule": sched.prepaymentSchedule, "amount": amount})
    db.commit()
    return {"month": start, "entries": created}


def delete_prepayment_run(db, month: datetime) -> int:
    rows = db.scalars(select(m.Prepayments).where(m.Prepayments.generatedMonth == period_key(month))).all()
    for row in rows:
        gl.remove(db, row.voucherTypeId, row.voucherNo)
        db.delete(row)
    db.commit()
    return len(rows)


# ------------------------------------------------------------------ budgets
def set_budget_lines(db, budget_id: int, lines) -> None:
    budget = db.get(m.BudgetMaster, budget_id)
    if budget is None:
        raise NotFound(f"Budget {budget_id} not found")
    for line in lines:
        get_ledger(db, line.ledgerId)
    db.execute(delete(m.BudgetDetails).where(m.BudgetDetails.budgetMasterId == budget_id))
    db.add_all(m.BudgetDetails(budgetMasterId=budget_id, particular=str(l.ledgerId), debit=q(l.debit), credit=q(l.credit),
                               extraDate=datetime.now(), extra1="", extra2="") for l in lines)
    budget.totalDr = q(sum((l.debit for l in lines), ZERO))
    budget.totalCr = q(sum((l.credit for l in lines), ZERO))
    db.commit()


def budget_variance(db, budget_id: int) -> dict:
    budget = db.get(m.BudgetMaster, budget_id)
    if budget is None:
        raise NotFound(f"Budget {budget_id} not found")
    LP = m.LedgerPosting
    rows = []
    for line in db.scalars(select(m.BudgetDetails).where(m.BudgetDetails.budgetMasterId == budget_id)):
        ledger_id = int(line.particular) if (line.particular or "").isdigit() else None
        ledger = db.get(m.AccountLedger, ledger_id) if ledger_id else None
        actual_dr, actual_cr = (d(x) for x in db.execute(
            select(func.coalesce(func.sum(LP.debit), 0), func.coalesce(func.sum(LP.credit), 0)).where(
                LP.ledgerId == ledger_id, LP.date >= budget.fromDate, LP.date <= budget.toDate)).one()) if ledger_id else (ZERO, ZERO)
        budgeted = d(line.debit) - d(line.credit)
        actual = actual_dr - actual_cr
        rows.append({"ledgerId": ledger_id, "ledgerName": ledger.ledgerName if ledger else line.particular,
                     "budget": budgeted, "actual": actual, "variance": budgeted - actual,
                     "usedPercent": (actual / budgeted * 100).quantize(Decimal("0.1")) if budgeted else None})
    return {"budgetMasterId": budget_id, "budgetName": budget.budgetName, "fromDate": budget.fromDate,
            "toDate": budget.toDate, "rows": rows}


# ------------------------------------------------------------------ vehicle services
SERVICE = m.VtVehicleServiceHeader.__table__
SERVICE_ITEMS = m.VtVehicleServiceDetails.__table__
VEHICLE = m.VtVehVehicleMaster.__table__

# Part tables filled from the service form: (body field, model, total = qty x price columns)
PARTS = {
    "tyres": (m.VtVehicleTyreServiceDtls, "TyreQty", "TyreUnitPrice"),
    "batteries": (m.VtVehicleBatteryServiceDtls, None, "BatteryUnitPrice"),
    "wheelAlignments": (m.VtVehicleWheelAlignDtls, "TyreQty", "UnitPrice"),
    "wheelRotations": (m.VtVehicleWheelRotationDtls, "TyreQty", "UnitPrice"),
}
PART_REFS = {"TyreBrandId": m.VtTyreBrandMaster, "TyreSupplierId": m.VtTyreSupplierMaster,
             "BatteryBrandId": m.VtBatteryBrandMaster, "BatterySupplierId": m.VtBatterySupplierMaster}


def service_out(db, service_id: int) -> dict:
    row = db.execute(select(SERVICE).where(SERVICE.c.VehicleServiceId == service_id)).mappings().first()
    if row is None:
        raise NotFound("Service record not found")
    names = dict(db.execute(select(m.VtVehServiceMaster.ServiceId, m.VtVehServiceMaster.ServiceName)).all())
    items = [r.ServiceId for r in db.execute(select(SERVICE_ITEMS.c.ServiceId).where(SERVICE_ITEMS.c.VehicleServiceId == service_id))]
    out = {**dict(row), "services": [{"serviceId": i, "serviceName": names.get(i)} for i in items]}
    total = ZERO
    for key, (model, qty, price) in PARTS.items():
        parts = db.scalars(select(model).where(model.VehicleServiceId == service_id).order_by(model.Id)).all()
        out[key] = [{c.key: getattr(x, c.key) for c in x.__mapper__.column_attrs} for x in parts]
        total += sum((d(getattr(x, price)) * (getattr(x, qty) if qty else 1) for x in parts), ZERO)
    out["partsTotal"] = money(total)
    return out


def save_service(db, body, user: CurrentUser, service_id: int | None = None) -> dict:
    vehicle = db.execute(select(VEHICLE).where(VEHICLE.c.VehicleId == body.VehicleId)).mappings().first()
    if vehicle is None:
        raise NotFound("Vehicle not found")
    if db.get(m.VtGarageMaster, body.GarageId) is None:
        raise NotFound(f"Garage {body.GarageId} not found")
    for sid in body.serviceIds:
        if db.get(m.VtVehServiceMaster, sid) is None:
            raise NotFound(f"Service type {sid} not found")
    for key in PARTS:
        for part in getattr(body, key):
            for field, model in PART_REFS.items():
                value = getattr(part, field, None)
                if value is not None and db.get(model, value) is None:
                    raise NotFound(f"{field} {value} not found")
    values = {"VehicleId": body.VehicleId, "ServiceDate": body.ServiceDate, "ServiceKm": body.ServiceKm,
              "GarageId": body.GarageId, "Remarks": body.Remarks, "NextDueService": body.NextDueService,
              "AlertDate": body.AlertDate, "UpdatedDate": datetime.now(), "UpdatedBy": user.userId}
    if service_id is None:
        service_id = db.execute(insert(SERVICE).values(**values, CreatedDate=datetime.now(), CreatedBy=user.userId)
                                ).inserted_primary_key[0]
    else:
        service_out(db, service_id)
        db.execute(update(SERVICE).where(SERVICE.c.VehicleServiceId == service_id).values(**values))
        db.execute(delete(SERVICE_ITEMS).where(SERVICE_ITEMS.c.VehicleServiceId == service_id))
        delete_parts(db, service_id)
    now = datetime.now()
    for key, (model, _, _) in PARTS.items():
        for part in getattr(body, key):
            db.add(model(VehicleId=body.VehicleId, VehicleServiceId=service_id, CreatedDate=now, CreatedBy=user.userId,
                         UpdatedDate=now, UpdatedBy=user.userId, **part.model_dump()))
    if body.serviceIds:
        db.execute(insert(SERVICE_ITEMS), [{"VehicleServiceId": service_id, "ServiceId": s} for s in body.serviceIds])
    vehicle_values = {"NextDueService": body.NextDueService, "AlertDate": body.AlertDate}
    if body.ServiceKm and body.ServiceKm > (vehicle["LatestKmRdg"] or 0):
        vehicle_values["LatestKmRdg"] = body.ServiceKm
    db.execute(update(VEHICLE).where(VEHICLE.c.VehicleId == body.VehicleId).values(**vehicle_values))
    db.commit()
    return service_out(db, service_id)


def delete_parts(db, service_id: int) -> None:
    for model, _, _ in PARTS.values():
        db.execute(delete(model).where(model.VehicleServiceId == service_id))


def services_due(db, as_of: datetime) -> list[dict]:
    rows = db.execute(select(VEHICLE.c.VehicleId, VEHICLE.c.PlateNo, VEHICLE.c.VHType, VEHICLE.c.LatestKmRdg,
                             VEHICLE.c.NextDueService, VEHICLE.c.AlertDate)).mappings()
    due = []
    for r in rows:
        by_km = r["NextDueService"] and (r["LatestKmRdg"] or 0) >= r["NextDueService"]
        by_date = r["AlertDate"] and r["AlertDate"] <= as_of
        if by_km or by_date:
            due.append({**dict(r), "dueBy": "km and date" if by_km and by_date else ("km" if by_km else "date")})
    return due


def expiring(db, as_of: datetime, days: int) -> list[dict]:
    """Vehicles whose registration or insurance expires within `days` (already expired included)."""
    limit = as_of + timedelta(days=days)
    out = []
    for r in db.execute(select(VEHICLE.c.VehicleId, VEHICLE.c.PlateNo, VEHICLE.c.RegistrationExpiryDate,
                               VEHICLE.c.InsuranceExpDate)).mappings():
        for what, column in (("registration", "RegistrationExpiryDate"), ("insurance", "InsuranceExpDate")):
            when = r[column]
            if when and when <= limit:
                out.append({"VehicleId": r["VehicleId"], "PlateNo": r["PlateNo"], "document": what, "expiresOn": when,
                            "daysLeft": (when.date() - as_of.date()).days})
    return sorted(out, key=lambda x: x["expiresOn"])
