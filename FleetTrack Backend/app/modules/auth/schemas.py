from pydantic import Field

from app.shared.schemas import APIModel


class LoginRequest(APIModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=200)


class UserSummary(APIModel):
    userId: int
    userName: str
    roleId: int | None = None
    roleName: str | None = None
    isAdmin: bool = False


class LoginResponse(APIModel):
    user: UserSummary
    expiresIn: int


class PrivilegeOut(APIModel):
    formName: str
    action: str


class MeResponse(UserSummary):
    privileges: list[PrivilegeOut] = []


class ChangePasswordRequest(APIModel):
    currentPassword: str
    newPassword: str = Field(min_length=6, max_length=200)
