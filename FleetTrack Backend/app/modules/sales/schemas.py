from datetime import datetime
from decimal import Decimal

from pydantic import Field

from app.shared.schemas import APIModel
from app.modules.vouchers.schemas import AllocationIn  # noqa: F401  (re-exported for clients)


class SalesLineIn(APIModel):
    itemTypeId: int = Field(description="tbl_SalesDetailItemType: Rent, Salik, Traffic Fine, …")
    vehicleId: int | None = None
    description: str | None = Field(default=None, max_length=500)
    qty: Decimal = Field(gt=0)
    rate: Decimal = Field(ge=0)
    unitId: int = 1
    discount: Decimal = Field(default=Decimal("0"), ge=0)
    taxId: int | None = None


class SalesInvoiceIn(APIModel):
    voucherTypeId: int
    voucherNo: str | None = None
    date: datetime
    ledgerId: int = Field(description="Customer, or a cash/bank ledger for cash sales")
    salesAccount: int = Field(description="Income ledger credited with the invoice value")
    employeeId: int | None = Field(default=None, description="Salesman")
    customerName: str | None = None
    lpoNo: str | None = None
    creditPeriod: int = Field(default=0, ge=0)
    exchangeRateId: int = 1
    billDiscount: Decimal = Field(default=Decimal("0"), ge=0)
    narration: str | None = None
    contractId: int | None = None
    contractRefNo: str | None = None
    trafficFineNo: str | None = None
    vehicleNos: str | None = None
    location: str | None = Field(default=None, description="Stored in extra1, as the desktop app does")
    post: bool = True
    lines: list[SalesLineIn] = Field(min_length=1)


class SalesReturnLineIn(SalesLineIn):
    salesDetailsId: int | None = Field(default=None, description="Invoice line being returned")


class SalesReturnIn(APIModel):
    voucherTypeId: int
    voucherNo: str | None = None
    date: datetime
    salesMasterId: int | None = Field(default=None, description="Invoice being returned (optional)")
    ledgerId: int
    salesAccount: int
    employeeId: int | None = None
    exchangeRateId: int = 1
    discount: Decimal = Field(default=Decimal("0"), ge=0)
    narration: str | None = None
    post: bool = True
    lines: list[SalesReturnLineIn] = Field(min_length=1)


class QuotationLineIn(APIModel):
    itemDescription: str = Field(min_length=1, max_length=500)
    unitId: int = 1
    qty: Decimal = Field(gt=0)
    rate: Decimal = Field(ge=0)


class SalesQuotationIn(APIModel):
    voucherTypeId: int
    voucherNo: str | None = None
    date: datetime
    ledgerId: int
    employeeId: int | None = None
    pricinglevelId: int | None = None
    exchangeRateId: int = 1
    approved: bool = False
    narration: str | None = None
    lines: list[QuotationLineIn] = Field(min_length=1)


class DeliveryLineIn(APIModel):
    productId: int
    qty: Decimal = Field(gt=0)
    rate: Decimal = Field(ge=0)
    unitId: int | None = None
    batchId: int | None = None
    godownId: int | None = None
    rackId: int | None = None


class DeliveryNoteIn(APIModel):
    voucherTypeId: int
    voucherNo: str | None = None
    date: datetime
    ledgerId: int
    employeeId: int | None = None
    quotationMasterId: int | None = None
    exchangeRateId: int = 1
    lrNo: str | None = None
    transportationCompany: str | None = None
    narration: str | None = None
    lines: list[DeliveryLineIn] = Field(min_length=1)
