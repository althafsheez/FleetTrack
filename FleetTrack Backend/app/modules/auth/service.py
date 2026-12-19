from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_legacy_ids
from app.core.exceptions import BusinessRuleError, Unauthorized
from app.core.security import hash_password, is_hashed, password_for_storage, verify_password
from app.db.models import Privilege, Role, User

# Checked against unknown usernames so the response time does not reveal which ones exist.
_DUMMY_HASH = hash_password("timing-equaliser")


def summary(db: Session, user: User) -> dict:
    role = db.get(Role, user.roleId) if user.roleId else None
    return {
        "userId": user.userId, "userName": user.userName, "roleId": user.roleId,
        "roleName": role.role if role else None,
        "isAdmin": user.roleId == get_legacy_ids().admin_role_id,
    }


def authenticate(db: Session, username: str, password: str) -> User:
    user = db.scalar(select(User).where(func.lower(User.userName) == username.strip().lower()))
    if user is None:
        verify_password(password, _DUMMY_HASH)
        raise Unauthorized("Invalid username or password")
    if not verify_password(password, user.password) or not user.active:
        raise Unauthorized("Invalid username or password")
    if not is_hashed(user.password):
        # Plain-text password left by the desktop app: upgrade it now that we have it.
        user.password = password_for_storage(password)
        db.commit()
    return user


def me(db: Session, user_id: int) -> dict:
    user = db.get(User, user_id)
    privileges = db.execute(
        select(Privilege.formName, Privilege.action).where(Privilege.roleId == user.roleId)
        .order_by(Privilege.formName, Privilege.action)
    ).mappings().all()
    return {**summary(db, user), "privileges": [dict(p) for p in privileges]}


def change_password(db: Session, user_id: int, current: str, new: str) -> User:
    user = db.get(User, user_id)
    if not verify_password(current, user.password):
        raise BusinessRuleError("Current password is incorrect")
    user.password = password_for_storage(new)
    db.commit()
    return user
