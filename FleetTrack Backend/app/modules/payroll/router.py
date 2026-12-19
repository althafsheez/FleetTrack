from datetime import datetime
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, status
from fastapi.responses import Response
from pydantic import Field
from sqlalchemy import func, select

from pydantic import EmailStr

from app.core.exceptions import BusinessRuleError, Conflict, NotFound
from app.core.mail import send_mail
from app.db import models as m
from app.modules.prints.render import PrintDoc, render
from app.modules.prints.words import amount_in_words
from app.shared.crud import CrudResource, build_router
from app.shared.deps import DbSession, require_privilege
from app.shared.documents_api import build_document_router
from app.shared.pagination import PageParams, page_params, paginate
from app.shared.schemas import APIModel, Page

from . import services as s

router = APIRouter()


# ------------------------------------------------------------------ schemas
class PackageItemIn(APIModel):
    payHeadId: int
    amount: Decimal = Field(ge=0)
    narration: str | None = None


class PackageIn(APIModel):
    salaryPackageName: str = Field(min_length=1, max_length=200)
    isActive: bool = True
    narration: str | None = None
    items: list[PackageItemIn] = Field(min_length=1)


class AttendanceEntry(APIModel):
    employeeId: int
    status: Literal["Present", "Absent", "Half Day"]
    narration: str | None = None


class AttendanceIn(APIModel):
    narration: str | None = None
    entries: list[AttendanceEntry]


class MonthPackage(APIModel):
    employeeId: int
    salaryPackageId: int


class AdvanceIn(APIModel):
    voucherTypeId: int
    voucherNo: str | None = None
    date: datetime
    employeeId: int
    ledgerId: int = Field(description="Cash or bank account paid from")
    amount: Decimal = Field(gt=0)
    salaryMonth: datetime = Field(description="Month whose salary recovers the advance")
    chequeNo: str | None = None
    chequeDate: datetime | None = None
    narration: str | None = None


class SalaryLine(APIModel):
    employeeId: int
    salary: Decimal = Field(ge=0)
    bonus: Decimal = Field(Decimal(0), ge=0)
    deduction: Decimal = Field(Decimal(0), ge=0)
    lop: Decimal = Field(Decimal(0), ge=0, description="Loss of pay")
    advance: Decimal = Field(Decimal(0), ge=0, description="Advance recovered")


class SalaryVoucherIn(APIModel):
    voucherTypeId: int
    voucherNo: str | None = None
    date: datetime
    month: datetime
    ledgerId: int = Field(description="Cash or bank account paid from")
    narration: str | None = None
    lines: list[SalaryLine] = Field(min_length=1)


class DailyLine(APIModel):
    employeeId: int
    wage: Decimal = Field(gt=0)


class DailySalaryVoucherIn(APIModel):
    voucherTypeId: int
    voucherNo: str | None = None
    date: datetime
    salaryDate: datetime = Field(description="The working day being paid for")
    ledgerId: int = Field(description="Cash or bank account paid from")
    narration: str | None = None
    lines: list[DailyLine] = Field(min_length=1)


# ------------------------------------------------------------------ employees and bonus/deduction (CRUD)
def _unique_code(db, employee, _creating):
    if employee.employeeCode:
        stmt = select(m.Employee.employeeId).where(func.lower(m.Employee.employeeCode) == employee.employeeCode.lower())
        if employee.employeeId:
            stmt = stmt.where(m.Employee.employeeId != employee.employeeId)
        if db.scalar(stmt):
            raise Conflict(f"Employee code '{employee.employeeCode}' is already used")


router.include_router(build_router(CrudResource(
    m.Employee, "/employees", "Payroll: Employees", "Employee", required=("employeeName", "designationId"),
    search_fields=("employeeName", "employeeCode", "mobileNumber"), order_by="employeeName",
    defaults={"isActive": True, "salaryType": "Monthly"}, form_name="frmEmployeeCreation", before_save=_unique_code,
    in_use_by=(m.SalaryVoucherDetails.employeeId, m.AdvancePayment.employeeId, m.DailyAttendanceDetails.employeeId))))
router.include_router(build_router(CrudResource(
    m.BonusDeduction, "/bonus-deductions", "Payroll: Bonus & deduction", "Bonus/deduction",
    required=("employeeId", "month"), defaults={"bonusAmount": Decimal(0), "deductionAmount": Decimal(0)},
    order_by="month", form_name="frmBonusDeduction")))

# ------------------------------------------------------------------ salary packages
packages = APIRouter(prefix="/salary-packages", tags=["Payroll: Salary packages"])
PKG_VIEW, PKG_SAVE = require_privilege("frmSalaryPackageCreation", "View"), require_privilege("frmSalaryPackageCreation", "Save")


@packages.get("", response_model=Page[dict], dependencies=[PKG_VIEW])
def list_packages(db: DbSession, page: PageParams = Depends(page_params)):
    data = paginate(db, select(m.SalaryPackage).order_by(m.SalaryPackage.salaryPackageName), page)
    data["items"] = [s.package_out(db, p) for p in data["items"]]
    return data


@packages.get("/{package_id}", dependencies=[PKG_VIEW])
def get_package(package_id: int, db: DbSession):
    pkg = db.get(m.SalaryPackage, package_id)
    if pkg is None:
        raise NotFound(f"Salary package {package_id} not found")
    return s.package_out(db, pkg)


@packages.post("", status_code=status.HTTP_201_CREATED, dependencies=[PKG_SAVE])
def create_package(body: PackageIn, db: DbSession):
    return s.package_out(db, s.save_package(db, body))


@packages.put("/{package_id}", dependencies=[PKG_SAVE])
def update_package(package_id: int, body: PackageIn, db: DbSession):
    return s.package_out(db, s.save_package(db, body, package_id))


@packages.delete("/{package_id}", status_code=status.HTTP_204_NO_CONTENT,
                 dependencies=[require_privilege("frmSalaryPackageCreation", "Delete")])
def delete_package(package_id: int, db: DbSession):
    pkg = db.get(m.SalaryPackage, package_id)
    if pkg is None:
        raise NotFound(f"Salary package {package_id} not found")
    for column in (m.Employee.defaultPackageId, m.MonthlySalaryDetails.salaryPackageId):
        if db.scalar(select(column).where(column == package_id).limit(1)) is not None:
            raise Conflict("The package is assigned to employees")
    db.query(m.SalaryPackageDetails).filter(m.SalaryPackageDetails.salaryPackageId == package_id).delete()
    db.delete(pkg)
    db.commit()


# ------------------------------------------------------------------ attendance and monthly packages
attendance = APIRouter(tags=["Payroll: Attendance"])


@attendance.get("/attendance/{date}", dependencies=[require_privilege("frmDailyAttendance", "View")])
def get_attendance(date: datetime, db: DbSession):
    return s.attendance_on(db, date)


@attendance.put("/attendance/{date}", dependencies=[require_privilege("frmDailyAttendance", "Save")],
                summary="Record the day's attendance (replaces earlier entries for that day)")
def put_attendance(date: datetime, body: AttendanceIn, db: DbSession):
    return s.save_attendance(db, date, body)


@attendance.put("/monthly-salary-packages/{month}", status_code=status.HTTP_204_NO_CONTENT,
                dependencies=[require_privilege("frmMonthlySalarySettings", "Save")],
                summary="Which package each employee is paid on for a month")
def put_month_packages(month: datetime, items: list[MonthPackage], db: DbSession):
    s.set_month_packages(db, month, items)


@attendance.get("/salary-vouchers/calculate", dependencies=[require_privilege("frmMonthlySalaryVoucher", "View")],
                summary="Suggested salary lines for a month: package, bonus, deductions, loss of pay, advances")
def calculate(month: datetime, db: DbSession):
    return s.calculate(db, month)


@attendance.get("/daily-salary-vouchers/calculate", dependencies=[require_privilege("frmDailySalaryVoucher", "View")],
                summary="Daily-wage employees and the wage due for a day from its attendance")
def calculate_daily(date: datetime, db: DbSession):
    return s.calculate_daily(db, date)


def _payslip(db, voucher_id: int, employee_id: int) -> bytes:
    voucher = db.get(m.SalaryVoucherMaster, voucher_id)
    line = db.scalar(select(m.SalaryVoucherDetails).where(m.SalaryVoucherDetails.salaryVoucherMasterId == voucher_id,
                                                         m.SalaryVoucherDetails.employeeId == employee_id)) if voucher else None
    if line is None:
        raise NotFound("Payslip not found")
    emp = db.get(m.Employee, employee_id)
    designation = db.get(m.Designation, emp.designationId) if emp and emp.designationId else None
    net = s.d(line.salary) + s.d(line.bonus) - s.d(line.deduction) - s.d(line.lop) - s.d(line.advance)
    company = db.scalar(select(m.Company).order_by(m.Company.companyId))
    doc = PrintDoc("Payslip", voucher.invoiceNo, voucher.date.strftime("%d/%m/%Y"),
                   [("Employee", emp.employeeName), ("Code", emp.employeeCode), ("Designation", designation.designationName if designation else ""),
                    ("Month", voucher.month.strftime("%B %Y"))],
                   [("Earnings / deductions", "text"), ("Amount", "money")],
                   [["Salary", line.salary], ["Bonus", line.bonus], ["Deductions", -s.d(line.deduction)],
                    ["Loss of pay", -s.d(line.lop)], ["Advance recovered", -s.d(line.advance)]],
                   [("Net pay", net)], amount_words=amount_in_words(net),
                   letterhead={"name": company.companyName, "address": company.address} if company else {})
    return render(doc)


@attendance.get("/salary-vouchers/{voucher_id}/payslips/{employee_id}.pdf", response_class=Response,
                dependencies=[require_privilege("frmMonthlySalaryVoucher", "View")])
def payslip(voucher_id: int, employee_id: int, db: DbSession):
    return Response(_payslip(db, voucher_id, employee_id), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="payslip-{voucher_id}-{employee_id}.pdf"'})


class PayslipEmailIn(APIModel):
    to: list[EmailStr] = Field([], max_length=5, description="Defaults to the employee's email")
    message: str = Field("Please find your payslip attached.", max_length=5000)


@attendance.post("/salary-vouchers/{voucher_id}/payslips/{employee_id}/email",
                 dependencies=[require_privilege("frmMonthlySalaryVoucher", "View")])
def email_payslip(voucher_id: int, employee_id: int, body: PayslipEmailIn, db: DbSession):
    pdf = _payslip(db, voucher_id, employee_id)
    emp = db.get(m.Employee, employee_id)
    to = list(body.to) or ([emp.email] if emp and emp.email else [])
    if not to:
        raise BusinessRuleError("The employee has no email address; give one in 'to'")
    voucher = db.get(m.SalaryVoucherMaster, voucher_id)
    send_mail(to, f"Payslip {voucher.month:%B %Y}", body.message,
              attachments=[(f"payslip-{voucher.month:%Y-%m}-{emp.employeeCode or employee_id}.pdf", pdf)])
    return {"sent": True, "to": to}


router.include_router(packages)
router.include_router(attendance)
router.include_router(build_document_router(s.advance_payment, prefix="/advance-payments", tag="Payroll: Advance payments",
                                            form_name="frmAdvancePayment", body_model=AdvanceIn))
router.include_router(build_document_router(s.daily_salary_voucher, prefix="/daily-salary-vouchers",
                                            tag="Payroll: Daily salary vouchers", form_name="frmDailySalaryVoucher",
                                            body_model=DailySalaryVoucherIn))
router.include_router(build_document_router(s.salary_voucher, prefix="/salary-vouchers", tag="Payroll: Salary vouchers",
                                            form_name="frmMonthlySalaryVoucher", body_model=SalaryVoucherIn))
