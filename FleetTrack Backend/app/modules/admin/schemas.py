from datetime import datetime

from pydantic import Field, model_validator

from app.shared.schemas import APIModel


class UserIn(APIModel):
    userName: str = Field(min_length=1, max_length=100)
    password: str | None = Field(default=None, min_length=6, max_length=200,
                                 description="Required when creating; omit on update to keep the current one")
    active: bool = True
    roleId: int
    narration: str | None = None


class UserOut(APIModel):
    userId: int
    userName: str | None
    active: bool | None
    roleId: int | None
    roleName: str | None = None
    narration: str | None = None


class PrivilegeItem(APIModel):
    formName: str = Field(min_length=1, max_length=100)
    action: str = Field(min_length=1, max_length=50)


class RolePrivileges(APIModel):
    roleId: int
    privileges: list[PrivilegeItem]


class FinancialYearIn(APIModel):
    fromDate: datetime
    toDate: datetime

    @model_validator(mode="after")
    def _order(self):
        if self.toDate <= self.fromDate:
            raise ValueError("toDate must be after fromDate")
        return self


class FinancialYearOut(APIModel):
    financialYearId: int
    fromDate: datetime
    toDate: datetime
    isCurrent: bool = False


class SettingOut(APIModel):
    settingsId: int
    settingsName: str | None
    status: str | None


class SettingUpdate(APIModel):
    status: str = Field(max_length=200)
