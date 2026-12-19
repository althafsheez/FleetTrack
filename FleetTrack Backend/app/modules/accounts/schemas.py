from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import EmailStr, Field

from app.shared.schemas import APIModel


class AccountGroupIn(APIModel):
    accountGroupName: str = Field(min_length=1, max_length=200)
    groupUnder: int = Field(description="Parent group id (the five roots point to 0)")
    nature: Literal["Assets", "Liabilities", "Income", "Expenses"] | None = Field(
        default=None, description="Inherited from the parent when omitted")
    affectGrossProfit: Literal["Yes", "No"] | None = None
    narration: str | None = None


class AccountGroupOut(APIModel):
    accountGroupId: int
    accountGroupName: str | None
    groupUnder: int | None
    nature: str | None
    affectGrossProfit: str | None
    isDefault: bool | None
    narration: str | None = None


class AccountGroupNode(AccountGroupOut):
    children: list["AccountGroupNode"] = []


class LedgerBase(APIModel):
    ledgerName: str = Field(min_length=1, max_length=200)
    ledgerNameInArabic: str | None = None
    openingBalance: Decimal = Field(default=Decimal("0"), ge=0)
    crOrDr: Literal["Dr", "Cr"] = "Dr"
    narration: str | None = None
    mailingName: str | None = None
    address: str | None = None
    phone: str | None = None
    mobile: str | None = None
    email: EmailStr | None = None
    creditPeriod: int | None = Field(default=0, ge=0)
    creditLimit: Decimal | None = Field(default=Decimal("0"), ge=0)
    pricinglevelId: int | None = None
    billByBill: bool = False
    tin: str | None = Field(default=None, description="TRN / VAT number")
    cst: str | None = None
    pan: str | None = None
    routeId: int | None = None
    areaId: int | None = None
    emirateId: int | None = None
    bankAccountNumber: str | None = None
    branchName: str | None = None
    branchCode: str | None = None
    isCorporate: bool | None = None
    empId: int | None = None
    Nationality: str | None = Field(default=None, max_length=3)
    CustomerIdNo: str | None = None
    CustomerIdExpiry: datetime | None = None


class LedgerIn(LedgerBase):
    accountGroupId: int


class PartyIn(LedgerBase):
    """Customer or supplier: the account group is fixed by the endpoint; billByBill defaults on."""
    billByBill: bool = True


class LedgerOut(LedgerBase):
    ledgerId: int
    accountGroupId: int | None
    accountGroupName: str | None = None
    isDefault: bool | None = None
    openingBalance: Decimal | None = None
    crOrDr: str | None = None
    billByBill: bool | None = None
    email: str | None = None


class LedgerBalance(APIModel):
    ledgerId: int
    ledgerName: str | None
    debit: Decimal
    credit: Decimal
    balance: Decimal
    side: Literal["Dr", "Cr"]


class OpenBillOut(APIModel):
    voucherTypeId: int
    voucherTypeName: str | None
    voucherNo: str
    invoiceNo: str | None
    date: datetime | None
    dueDate: datetime | None
    referenceType: str
    debit: Decimal
    credit: Decimal
    balance: Decimal
    side: Literal["Dr", "Cr"]


class TaxIn(APIModel):
    taxName: str = Field(min_length=1, max_length=100)
    applicableOn: Literal["Product", "Bill"] = "Product"
    rate: Decimal = Field(ge=0, le=100)
    calculatingMode: Literal["Tax Amount", "Bill Amount"] = "Bill Amount"
    narration: str | None = None
    isActive: bool = True


class TaxOut(TaxIn):
    taxId: int
    ledgerId: int | None = None
    applicableOn: str | None = None
    calculatingMode: str | None = None
    rate: Decimal | None = None
    isActive: bool | None = None
