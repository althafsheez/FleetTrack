"""Payroll: salary packages, attendance, advances and the monthly salary voucher.

Rules (from the desktop forms; confirm where marked):
- A package's total = additions - deductions (tbl_PayHead.type "Addition" / "Deduction").
- An employee's package for a month is the one set for that month (tbl_MonthlySalary), else their default.
- Loss of pay = package / days in month x absent days ("Absent" = 1 day, "Half Day" = 0.5). [confirm]
- Daily-wage employees (salaryType "Daily") earn dailyWage x days present. [confirm]
- Advances given for a salary month are recovered from that month's salary.
- Advance payment posts Salary Advance Dr / cash-bank Cr; the salary voucher posts Salary Dr (gross earned),
  Salary Advance Cr (recovered) and cash-bank Cr (net paid).
"""
from calendar import monthrange
from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import delete, func, select

from app.accounting import ledger as gl
from app.accounting.documents import DocumentService
from app.accounting.ledger import cr, dr
from app.accounting.voucher_types import TypeOfVoucher
from app.core.config import get_legacy_ids
from app.core.exceptions import BusinessRuleError, Conflict, NotFound
from app.db import models as m
from app.modules.accounts.service import assert_cash_or_bank
from app.shared.money import ZERO, d, q, round2


def month_start(value: datetime) -> datetime:
    return datetime(value.year, value.month, 1)


def month_end(value: datetime) -> datetime:
    return month_start(value) + timedelta(days=monthrange(value.year, value.month)[1]) - timedelta(microseconds=1)


# ------------------------------------------------------------------ packages
def package_total(db, items) -> Decimal:
    heads = {h.payHeadId: h for h in db.scalars(select(m.PayHead))}
    total = ZERO
    for item in items:
        head = heads.get(item.payHeadId)
        if head is None:
            raise NotFound(f"Pay head {item.payHeadId} not found")
        total += -d(item.amount) if (head.type or "").lower() == "deduction" else d(item.amount)
    return total


def save_package(db, body, package_id: int | None = None) -> m.SalaryPackage:
    dup = select(m.SalaryPackage.salaryPackageId).where(
        func.lower(m.SalaryPackage.salaryPackageName) == body.salaryPackageName.lower())
    if package_id:
        dup = dup.where(m.SalaryPackage.salaryPackageId != package_id)
    if db.scalar(dup):
        raise Conflict(f"Salary package '{body.salaryPackageName}' already exists")
    heads = [i.payHeadId for i in body.items]
    if len(heads) != len(set(heads)):
        raise BusinessRuleError("A pay head can appear only once in a package")
    if package_id:
        package = db.get(m.SalaryPackage, package_id)
        if package is None:
            raise NotFound(f"Salary package {package_id} not found")
    else:
        package = m.SalaryPackage(extra1="", extra2="")
        db.add(package)
    package.salaryPackageName, package.isActive = body.salaryPackageName, body.isActive
    package.narration, package.totalAmount, package.extraDate = body.narration or "", q(package_total(db, body.items)), datetime.now()
    db.flush()
    db.execute(delete(m.SalaryPackageDetails).where(m.SalaryPackageDetails.salaryPackageId == package.salaryPackageId))
    db.add_all(m.SalaryPackageDetails(salaryPackageId=package.salaryPackageId, payHeadId=i.payHeadId, amount=q(i.amount),
                                      narration=i.narration or "", extraDate=datetime.now(), extra1="", extra2="")
               for i in body.items)
    db.commit()
    return package


def package_out(db, package: m.SalaryPackage) -> dict:
    heads = {h.payHeadId: h for h in db.scalars(select(m.PayHead))}
    items = db.scalars(select(m.SalaryPackageDetails).where(
        m.SalaryPackageDetails.salaryPackageId == package.salaryPackageId)).all()
    return {"salaryPackageId": package.salaryPackageId, "salaryPackageName": package.salaryPackageName,
            "isActive": package.isActive, "narration": package.narration, "totalAmount": package.totalAmount,
            "items": [{"payHeadId": i.payHeadId, "payHeadName": heads[i.payHeadId].payHeadName if i.payHeadId in heads else None,
                       "type": heads[i.payHeadId].type if i.payHeadId in heads else None, "amount": i.amount,
                       "narration": i.narration} for i in items]}


# ------------------------------------------------------------------ attendance
STATUSES = {"Present": Decimal(0), "Absent": Decimal(1), "Half Day": Decimal("0.5")}


def save_attendance(db, on: datetime, body) -> dict:
    day = datetime(on.year, on.month, on.day)
    master = db.scalar(select(m.DailyAttendanceMaster).where(m.DailyAttendanceMaster.date == day))
    if master is None:
        master = m.DailyAttendanceMaster(date=day, extra1="", extra2="")
        db.add(master)
    master.narration, master.extraDate = body.narration or "", datetime.now()
    db.flush()
    db.execute(delete(m.DailyAttendanceDetails).where(
        m.DailyAttendanceDetails.dailyAttendanceMasterId == master.dailyAttendanceMasterId))
    for e in body.entries:
        if db.get(m.Employee, e.employeeId) is None:
            raise NotFound(f"Employee {e.employeeId} not found")
    db.add_all(m.DailyAttendanceDetails(dailyAttendanceMasterId=master.dailyAttendanceMasterId, employeeId=e.employeeId,
                                        status=e.status, narration=e.narration or "", extraDate=datetime.now(),
                                        extra1="", extra2="") for e in body.entries)
    db.commit()
    return attendance_on(db, day)


def attendance_on(db, on: datetime) -> dict:
    day = datetime(on.year, on.month, on.day)
    master = db.scalar(select(m.DailyAttendanceMaster).where(m.DailyAttendanceMaster.date == day))
    entries = [] if master is None else [
        {"employeeId": x.employeeId, "status": x.status, "narration": x.narration}
        for x in db.scalars(select(m.DailyAttendanceDetails).where(
            m.DailyAttendanceDetails.dailyAttendanceMasterId == master.dailyAttendanceMasterId))]
    return {"date": day, "narration": master.narration if master else None, "entries": entries}


def attendance_summary(db, month: datetime) -> dict[int, dict]:
    rows = db.execute(
        select(m.DailyAttendanceDetails.employeeId, m.DailyAttendanceDetails.status, func.count())
        .join(m.DailyAttendanceMaster, m.DailyAttendanceMaster.dailyAttendanceMasterId == m.DailyAttendanceDetails.dailyAttendanceMasterId)
        .where(m.DailyAttendanceMaster.date >= month_start(month), m.DailyAttendanceMaster.date <= month_end(month))
        .group_by(m.DailyAttendanceDetails.employeeId, m.DailyAttendanceDetails.status))
    out: dict[int, dict] = defaultdict(lambda: {"present": ZERO, "absentDays": ZERO, "marked": 0})
    for emp, status, count in rows:
        weight = STATUSES.get(status, Decimal(0))
        out[emp]["absentDays"] += weight * count
        out[emp]["present"] += (Decimal(1) - weight) * count
        out[emp]["marked"] += count
    return out


# ------------------------------------------------------------------ monthly package assignment
def set_month_packages(db, month: datetime, items) -> None:
    start = month_start(month)
    master = db.scalar(select(m.MonthlySalary).where(m.MonthlySalary.salaryMonth == start))
    if master is None:
        master = m.MonthlySalary(salaryMonth=start, narration="", extra1="", extra2="")
        db.add(master)
    master.extraDate = datetime.now()
    db.flush()
    db.execute(delete(m.MonthlySalaryDetails).where(m.MonthlySalaryDetails.monthlySalaryId == master.monthlySalaryId))
    for i in items:
        if db.get(m.Employee, i.employeeId) is None or db.get(m.SalaryPackage, i.salaryPackageId) is None:
            raise NotFound(f"Employee {i.employeeId} or package {i.salaryPackageId} not found")
    db.add_all(m.MonthlySalaryDetails(monthlySalaryId=master.monthlySalaryId, employeeId=i.employeeId,
                                      salaryPackageId=i.salaryPackageId, extraDate=datetime.now(), extra1="", extra2="")
               for i in items)
    db.commit()


def _month_packages(db, month: datetime) -> dict[int, int]:
    rows = db.execute(select(m.MonthlySalaryDetails.employeeId, m.MonthlySalaryDetails.salaryPackageId)
                      .join(m.MonthlySalary, m.MonthlySalary.monthlySalaryId == m.MonthlySalaryDetails.monthlySalaryId)
                      .where(m.MonthlySalary.salaryMonth == month_start(month)))
    return dict(rows.all())


# ------------------------------------------------------------------ salary calculation
def calculate(db, month: datetime, *, exclude_voucher_id: int | None = None) -> list[dict]:
    start, end = month_start(month), month_end(month)
    days = Decimal(monthrange(start.year, start.month)[1])
    packages = {p.salaryPackageId: p for p in db.scalars(select(m.SalaryPackage))}
    chosen = _month_packages(db, month)
    attendance = attendance_summary(db, month)
    bonus = defaultdict(lambda: [ZERO, ZERO])
    for b in db.scalars(select(m.BonusDeduction).where(m.BonusDeduction.month >= start, m.BonusDeduction.month <= end)):
        bonus[b.employeeId][0] += d(b.bonusAmount)
        bonus[b.employeeId][1] += d(b.deductionAmount)
    advances = defaultdict(lambda: ZERO)
    for a in db.scalars(select(m.AdvancePayment).where(m.AdvancePayment.salaryMonth >= start, m.AdvancePayment.salaryMonth <= end)):
        advances[a.employeeId] += d(a.amount)
    paid = paid_employees(db, month, exclude_voucher_id=exclude_voucher_id)
    rows = []
    for emp in db.scalars(select(m.Employee).where(m.Employee.isActive.is_not(False)).order_by(m.Employee.employeeName)):
        if emp.joiningDate and emp.joiningDate > end or emp.terminationDate and emp.terminationDate < start:
            continue
        att = attendance.get(emp.employeeId, {"present": ZERO, "absentDays": ZERO, "marked": 0})
        if (emp.salaryType or "").lower() == "daily":
            salary, lop, package_name = round2(d(emp.dailyWage) * att["present"]), ZERO, "Daily wage"
        else:
            pkg = packages.get(chosen.get(emp.employeeId) or emp.defaultPackageId)
            if pkg is None:
                continue
            salary, package_name = d(pkg.totalAmount), pkg.salaryPackageName
            lop = round2(salary / days * att["absentDays"])
        b, ded = bonus[emp.employeeId]
        adv = advances[emp.employeeId]
        net = salary + b - ded - lop - adv
        rows.append({"employeeId": emp.employeeId, "employeeCode": emp.employeeCode, "employeeName": emp.employeeName,
                     "package": package_name, "salary": salary, "bonus": b, "deduction": ded, "lop": lop,
                     "absentDays": att["absentDays"], "advance": adv, "netPay": net,
                     "alreadyPaid": emp.employeeId in paid})
    return rows


def paid_employees(db, month: datetime, *, exclude_voucher_id: int | None = None) -> set[int]:
    sv, sd = m.SalaryVoucherMaster, m.SalaryVoucherDetails
    stmt = select(sd.employeeId).join(sv, sv.salaryVoucherMasterId == sd.salaryVoucherMasterId).where(
        sv.month >= month_start(month), sv.month <= month_end(month))
    if exclude_voucher_id:
        stmt = stmt.where(sv.salaryVoucherMasterId != exclude_voucher_id)
    return set(db.scalars(stmt))


# ------------------------------------------------------------------ vouchers
class AdvancePaymentService(DocumentService):
    master, type_of_voucher, label = m.AdvancePayment, TypeOfVoucher.ADVANCE_PAYMENT, "Advance payment"

    def master_values(self, db, p):
        if db.get(m.Employee, p.employeeId) is None:
            raise NotFound(f"Employee {p.employeeId} not found")
        assert_cash_or_bank(db, p.ledgerId)
        return {"date": p.date, "employeeId": p.employeeId, "ledgerId": p.ledgerId, "amount": q(p.amount),
                "salaryMonth": month_start(p.salaryMonth), "chequenumber": p.chequeNo or "",
                "chequeDate": p.chequeDate or p.date, "narration": p.narration or ""}

    def validate(self, db, p, values, details, master_id=None):
        if paid_employees(db, p.salaryMonth) & {p.employeeId}:
            raise BusinessRuleError("That month's salary is already paid; choose a later salary month")

    def apply(self, db, master, details, ref, allocations):
        kw = {"chequeNo": master.chequenumber or "", "chequeDate": master.chequeDate}
        gl.post(db, ref, [dr(get_legacy_ids().ledger_salary_advance, master.amount, **kw), cr(master.ledgerId, master.amount, **kw)])


class SalaryVoucherService(DocumentService):
    master, detail, detail_fk = m.SalaryVoucherMaster, m.SalaryVoucherDetails, "salaryVoucherMasterId"
    type_of_voucher, label = TypeOfVoucher.MONTHLY_SALARY, "Salary voucher"

    def master_values(self, db, p):
        assert_cash_or_bank(db, p.ledgerId)
        total = sum((l.salary + l.bonus - l.deduction - l.lop - l.advance for l in p.lines), ZERO)
        if total < 0:
            raise BusinessRuleError("The net salary cannot be negative")
        return {"date": p.date, "ledgerId": p.ledgerId, "month": month_start(p.month), "totalAmount": q(total),
                "narration": p.narration or "", "IsGenerated": True, "IsPaid": True}

    def detail_values(self, db, p):
        return [{"employeeId": l.employeeId, "salary": q(l.salary), "bonus": q(l.bonus), "deduction": q(l.deduction),
                 "lop": q(l.lop), "advance": q(l.advance), "status": "Paid", "extra1": "", "extra2": ""} for l in p.lines]

    def validate(self, db, p, values, details, master_id=None):
        ids = [l.employeeId for l in p.lines]
        if len(ids) != len(set(ids)):
            raise BusinessRuleError("An employee can appear only once in a salary voucher")
        for emp_id in ids:
            if db.get(m.Employee, emp_id) is None:
                raise NotFound(f"Employee {emp_id} not found")
        already = paid_employees(db, p.month, exclude_voucher_id=master_id) & set(ids)
        if already:
            raise Conflict(f"Salary for {p.month:%B %Y} is already paid to employee(s) {sorted(already)}")

    def apply(self, db, master, details, ref, allocations):
        ids = get_legacy_ids()
        gross = sum((d(x.salary) + d(x.bonus) - d(x.deduction) - d(x.lop) for x in details), ZERO)
        advance = sum((d(x.advance) for x in details), ZERO)
        gl.post(db, ref, [dr(ids.ledger_salary, gross), cr(ids.ledger_salary_advance, advance),
                          cr(master.ledgerId, master.totalAmount)])


advance_payment = AdvancePaymentService()
salary_voucher = SalaryVoucherService()
