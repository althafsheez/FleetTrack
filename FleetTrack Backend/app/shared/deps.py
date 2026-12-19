"""Shared FastAPI dependencies: database session, current user, privileges, financial year."""
from dataclasses import dataclass
from datetime import date, datetime
from typing import Annotated

import hmac

from fastapi import Depends, Header
from fastapi.security import APIKeyCookie
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_legacy_ids, get_settings
from app.core.database import get_db
from app.core.exceptions import Forbidden, NotFound, Unauthorized
from app.core.security import InvalidSession, decode_session_token, password_fingerprint
from app.db.models import FinancialYear, Privilege, User

# Declared so the OpenAPI docs show cookie auth; the value itself is read below.
session_cookie = APIKeyCookie(name=get_settings().session_cookie_name, auto_error=False,
                              description="Set by POST /auth/login")

DbSession = Annotated[Session, Depends(get_db)]


@dataclass(frozen=True)
class CurrentUser:
    userId: int
    userName: str
    roleId: int | None

    @property
    def is_admin(self) -> bool:
        return self.roleId == get_legacy_ids().admin_role_id


def get_current_user(db: DbSession, token: Annotated[str | None, Depends(session_cookie)]) -> CurrentUser:
    if not token:
        raise Unauthorized("Authentication required")
    try:
        payload = decode_session_token(token)
    except InvalidSession:
        raise Unauthorized("Session is invalid or has expired") from None
    user = db.get(User, int(payload["sub"]))
    if user is None or not user.active:
        raise Unauthorized("User is inactive or no longer exists")
    if not hmac.compare_digest(payload.get("pwd", ""), password_fingerprint(user.password)):
        raise Unauthorized("Password changed; please sign in again")
    return CurrentUser(userId=user.userId, userName=user.userName or "", roleId=user.roleId)


CurrentUserDep = Annotated[CurrentUser, Depends(get_current_user)]


def has_privilege(db: Session, user: CurrentUser, form_name: str, action: str) -> bool:
    if user.is_admin:
        return True
    return db.scalar(
        select(Privilege.privilegeId).where(
            Privilege.roleId == user.roleId, Privilege.formName == form_name, Privilege.action == action
        )
    ) is not None


def require_privilege(form_name: str, action: str):
    """Dependency factory mirroring the desktop app's CheckUserPrivilege.PrivilegeCheck.
    ``form_name`` is the WinForms form name stored in tbl_Privilege (e.g. "frmPaymentVoucher")."""
    def _check(db: DbSession, user: CurrentUserDep) -> CurrentUser:
        if not has_privilege(db, user, form_name, action):
            raise Forbidden(f"You do not have the '{action}' privilege on {form_name}")
        return user
    _check.__name__ = f"require_{form_name}_{action}"
    return Depends(_check)


@dataclass(frozen=True)
class FinancialYearCtx:
    financialYearId: int
    fromDate: datetime
    toDate: datetime

    def contains(self, value: datetime | date) -> bool:
        day = value.date() if isinstance(value, datetime) else value
        return self.fromDate.date() <= day <= self.toDate.date()


def resolve_financial_year(db: Session, financial_year_id: int | None = None) -> FinancialYearCtx:
    if financial_year_id is not None:
        fy = db.get(FinancialYear, financial_year_id)
        if fy is None:
            raise NotFound(f"Financial year {financial_year_id} not found")
    else:
        now = datetime.now()
        fy = db.scalar(
            select(FinancialYear).where(FinancialYear.fromDate <= now, FinancialYear.toDate >= now)
        ) or db.scalar(select(FinancialYear).order_by(FinancialYear.toDate.desc()))
        if fy is None:
            raise NotFound("No financial year is configured")
    return FinancialYearCtx(fy.financialYearId, fy.fromDate, fy.toDate)


def financial_year_for_date(db: Session, on: datetime) -> FinancialYearCtx:
    fy = db.scalar(select(FinancialYear).where(FinancialYear.fromDate <= on, FinancialYear.toDate >= on))
    if fy is None:
        from app.core.exceptions import BusinessRuleError
        raise BusinessRuleError(f"No financial year covers {on:%Y-%m-%d}")
    return FinancialYearCtx(fy.financialYearId, fy.fromDate, fy.toDate)


def get_financial_year(
    db: DbSession,
    x_financial_year_id: Annotated[int | None, Header(alias="X-Financial-Year-Id")] = None,
) -> FinancialYearCtx:
    """The financial year a request works in: the ``X-Financial-Year-Id`` header if sent,
    otherwise the year containing today (falling back to the latest year)."""
    return resolve_financial_year(db, x_financial_year_id)


FinancialYearDep = Annotated[FinancialYearCtx, Depends(get_financial_year)]


def require_privilege_by_method(form_name: str):
    """GET needs "View"; POST/PUT/PATCH need "Save"; DELETE needs "Delete"."""
    from fastapi import Request

    def _check(request: Request, db: DbSession, user: CurrentUserDep) -> CurrentUser:
        action = {"GET": "View", "HEAD": "View", "DELETE": "Delete"}.get(request.method, "Save")
        if not has_privilege(db, user, form_name, action):
            raise Forbidden(f"You do not have the '{action}' privilege on {form_name}")
        return user
    _check.__name__ = f"require_{form_name}_by_method"
    return Depends(_check)
