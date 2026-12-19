"""Administration: users, roles and privileges, company, financial years, settings,
voucher types and voucher numbering rules."""
from datetime import datetime

from fastapi import APIRouter, Depends, status
from sqlalchemy import delete, func, select

from app.core.config import get_legacy_ids
from app.core.exceptions import BusinessRuleError, Conflict, NotFound
from app.core.security import password_for_storage
from app.db import models as m
from app.shared.crud import CrudResource, build_router
from app.shared.deps import CurrentUserDep, DbSession, FinancialYearDep, require_privilege
from app.shared.pagination import PageParams, page_params, paginate
from app.shared.schemas import Page

from .schemas import (FinancialYearIn, FinancialYearOut, RolePrivileges, SettingOut, SettingUpdate, UserIn,
                      UserOut)

router = APIRouter()
users = APIRouter(prefix="/users", tags=["Admin: Users & Roles"])
ADMIN_VIEW = require_privilege("frmUserCreation", "View")
ADMIN_SAVE = require_privilege("frmUserCreation", "Save")


def _user_out(db, user: m.User) -> dict:
    role = db.get(m.Role, user.roleId) if user.roleId else None
    return {**{k: getattr(user, k) for k in ("userId", "userName", "active", "roleId", "narration")},
            "roleName": role.role if role else None}


@users.get("", response_model=Page[UserOut], dependencies=[ADMIN_VIEW])
def list_users(db: DbSession, page: PageParams = Depends(page_params)):
    data = paginate(db, select(m.User).order_by(m.User.userName), page)
    data["items"] = [_user_out(db, u) for u in data["items"]]
    return data


@users.get("/{user_id}", response_model=UserOut, dependencies=[ADMIN_VIEW])
def get_user(user_id: int, db: DbSession):
    user = db.get(m.User, user_id)
    if user is None:
        raise NotFound(f"User {user_id} not found")
    return _user_out(db, user)


def _validate_user(db, body: UserIn, exclude_id=None):
    stmt = select(m.User.userId).where(func.lower(m.User.userName) == body.userName.lower())
    if exclude_id:
        stmt = stmt.where(m.User.userId != exclude_id)
    if db.scalar(stmt):
        raise Conflict(f"User name '{body.userName}' is taken")
    if db.get(m.Role, body.roleId) is None:
        raise NotFound(f"Role {body.roleId} not found")


@users.post("", response_model=UserOut, status_code=201, dependencies=[ADMIN_SAVE])
def create_user(body: UserIn, db: DbSession):
    _validate_user(db, body)
    if not body.password:
        raise BusinessRuleError("password is required for a new user")
    user = m.User(userName=body.userName, password=password_for_storage(body.password), active=body.active,
                  roleId=body.roleId, narration=body.narration or "", extraDate=datetime.now(), extra1="", extra2="")
    db.add(user)
    db.commit()
    return _user_out(db, user)


@users.put("/{user_id}", response_model=UserOut, dependencies=[ADMIN_SAVE])
def update_user(user_id: int, body: UserIn, db: DbSession, current: CurrentUserDep):
    user = db.get(m.User, user_id)
    if user is None:
        raise NotFound(f"User {user_id} not found")
    _validate_user(db, body, exclude_id=user_id)
    if user_id == current.userId and (not body.active or body.roleId != user.roleId):
        raise BusinessRuleError("You cannot deactivate yourself or change your own role")
    user.userName, user.active, user.roleId, user.narration = body.userName, body.active, body.roleId, body.narration
    if body.password:
        user.password = password_for_storage(body.password)
    db.commit()
    return _user_out(db, user)


@users.delete("/{user_id}", status_code=204, dependencies=[require_privilege("frmUserCreation", "Delete")])
def delete_user(user_id: int, db: DbSession, current: CurrentUserDep):
    if user_id == current.userId:
        raise BusinessRuleError("You cannot delete your own account")
    user = db.get(m.User, user_id)
    if user is None:
        raise NotFound(f"User {user_id} not found")
    for model in (m.PaymentMaster, m.ReceiptMaster, m.JournalMaster, m.SalesMaster, m.PurchaseMaster):
        if db.scalar(select(model.userId).where(model.userId == user_id).limit(1)) is not None:
            raise Conflict("This user has entered vouchers; deactivate the account instead")
    db.delete(user)
    db.commit()


# ---------------------------------------------------------------- privileges
privileges = APIRouter(prefix="/roles", tags=["Admin: Users & Roles"])


@privileges.get("/{role_id}/privileges", response_model=RolePrivileges, dependencies=[ADMIN_VIEW])
def get_role_privileges(role_id: int, db: DbSession):
    if db.get(m.Role, role_id) is None:
        raise NotFound(f"Role {role_id} not found")
    rows = db.execute(select(m.Privilege.formName, m.Privilege.action).where(m.Privilege.roleId == role_id)
                      .order_by(m.Privilege.formName, m.Privilege.action)).mappings().all()
    return {"roleId": role_id, "privileges": [dict(r) for r in rows]}


@privileges.put("/{role_id}/privileges", response_model=RolePrivileges,
                dependencies=[require_privilege("frmRolePrivilegeSettings", "Save")])
def set_role_privileges(role_id: int, body: RolePrivileges, db: DbSession):
    """Replace the role's privilege set (the Role Privilege Settings screen)."""
    if db.get(m.Role, role_id) is None:
        raise NotFound(f"Role {role_id} not found")
    if role_id == get_legacy_ids().admin_role_id:
        raise BusinessRuleError("The administrator role always has every privilege")
    db.execute(delete(m.Privilege).where(m.Privilege.roleId == role_id))
    unique = {(p.formName, p.action) for p in body.privileges}
    db.add_all(m.Privilege(roleId=role_id, formName=f, action=a, extraDate=datetime.now(), exatra1="", extra2="")
               for f, a in sorted(unique))
    db.commit()
    return get_role_privileges(role_id, db)


# ---------------------------------------------------------------- company
company = APIRouter(prefix="/company", tags=["Admin: Company"])
_company_res = CrudResource(m.Company, "/company", "Admin: Company", "Company", name_field="companyName",
                            exclude=("logo",))
CompanyIn, CompanyOut = _company_res.schemas()


@company.get("", response_model=CompanyOut)
def get_company(db: DbSession):
    row = db.scalar(select(m.Company).order_by(m.Company.companyId))
    if row is None:
        raise NotFound("Company details are not set up")
    return row


@company.put("", response_model=CompanyOut, dependencies=[require_privilege("frmCompanyCreation", "Save")])
def update_company(body: CompanyIn, db: DbSession):  # type: ignore[valid-type]
    row = db.scalar(select(m.Company).order_by(m.Company.companyId))
    if row is None:
        row = m.Company(extra1="", extra2="")
        db.add(row)
    for key, value in body.model_dump().items():
        setattr(row, key, value)
    row.extraDate = datetime.now()
    db.commit()
    return row


# ---------------------------------------------------------------- financial years
years = APIRouter(prefix="/financial-years", tags=["Admin: Financial years"])


@years.get("", response_model=list[FinancialYearOut])
def list_years(db: DbSession, current: FinancialYearDep):
    rows = db.scalars(select(m.FinancialYear).order_by(m.FinancialYear.fromDate.desc()))
    return [{"financialYearId": r.financialYearId, "fromDate": r.fromDate, "toDate": r.toDate,
             "isCurrent": r.financialYearId == current.financialYearId} for r in rows]


@years.get("/current", response_model=FinancialYearOut,
           summary="The year requests use (X-Financial-Year-Id header, else the one containing today)")
def current_year(current: FinancialYearDep):
    return {**current.__dict__, "isCurrent": True}


@years.post("", response_model=FinancialYearOut, status_code=201,
            dependencies=[require_privilege("frmFinancialYear", "Save")])
def create_year(body: FinancialYearIn, db: DbSession):
    overlap = db.scalar(select(m.FinancialYear.financialYearId).where(
        m.FinancialYear.fromDate <= body.toDate, m.FinancialYear.toDate >= body.fromDate))
    if overlap:
        raise Conflict(f"The period overlaps financial year {overlap}")
    row = m.FinancialYear(fromDate=body.fromDate, toDate=body.toDate, extraDate=datetime.now(), extra1="", extra2="")
    db.add(row)
    db.commit()
    return {"financialYearId": row.financialYearId, "fromDate": row.fromDate, "toDate": row.toDate}


# ---------------------------------------------------------------- settings
settings = APIRouter(prefix="/settings", tags=["Admin: Settings"])


@settings.get("", response_model=list[SettingOut])
def list_settings(db: DbSession):
    return db.scalars(select(m.Settings).order_by(m.Settings.settingsName)).all()


@settings.put("/{name}", response_model=SettingOut, dependencies=[require_privilege("frmSettings", "Save")])
def update_setting(name: str, body: SettingUpdate, db: DbSession):
    row = db.scalar(select(m.Settings).where(m.Settings.settingsName == name))
    if row is None:
        raise NotFound(f"Setting '{name}' not found")
    row.status = body.status
    row.extraDate = datetime.now()
    db.commit()
    return row


# ---------------------------------------------------------------- assembled
router.include_router(users)
router.include_router(privileges)
router.include_router(build_router(CrudResource(
    m.Role, "/roles", "Admin: Users & Roles", "Role", name_field="role", form_name="frmRole",
    in_use_by=(m.User.roleId, m.Privilege.roleId))))
router.include_router(company)
router.include_router(years)
router.include_router(settings)
router.include_router(build_router(CrudResource(
    m.VoucherType, "/voucher-types", "Admin: Voucher types", "Voucher type", name_field="voucherTypeName",
    required=("typeOfVoucher", "methodOfVoucherNumbering"), defaults={"isActive": True, "isTaxApplicable": False},
    search_fields=("voucherTypeName", "typeOfVoucher"), form_name="frmVoucherType",
    in_use_by=(m.LedgerPosting.voucherTypeId, m.SuffixPrefix.voucherTypeId))))
router.include_router(build_router(CrudResource(
    m.SuffixPrefix, "/voucher-numbering", "Admin: Voucher types", "Numbering rule",
    required=("voucherTypeId", "fromDate", "toDate"), defaults={"startIndex": 1, "prefillWithZero": False},
    form_name="frmSuffixPrefixSettings", order_by="fromDate")))
