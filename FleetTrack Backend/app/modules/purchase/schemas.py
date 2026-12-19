from datetime import datetime
from decimal import Decimal

from pydantic import Field

from app.shared.schemas import APIModel


class PurchaseLineIn(APIModel):
    productId: int | None = Field(default=None, description="Inventory item; stock is received when set")
    vehicleId: int | None = None
    description: str | None = Field(default=None, max_length=500)
    qty: Decimal = Field(gt=0)
    rate: Decimal = Field(ge=0)
    unitId: int | None = None
    taxId: int | None = None
    orderDetailsId: int | None = None
    godownId: int | None = None
    rackId: int | None = None
    batchId: int | None = None


class PurchaseInvoiceIn(APIModel):
    voucherTypeId: int
    voucherNo: str | None = None
    date: datetime
    ledgerId: int = Field(description="Supplier, or a cash/bank ledger for cash purchases")
    purchaseAccount: int = Field(description="Ledger debited with the purchase value")
    vendorInvoiceNo: str | None = None
    vendorInvoiceDate: datetime | None = None
    creditPeriod: int = Field(default=0, ge=0)
    exchangeRateId: int = 1
    billDiscount: Decimal = Field(default=Decimal("0"), ge=0)
    purchaseOrderMasterId: int | None = None
    lrNo: str | None = None
    transportationCompany: str | None = None
    isMiscPurchase: bool = False
    isFaPurchase: bool = False
    narration: str | None = None
    post: bool = True
    lines: list[PurchaseLineIn] = Field(min_length=1)


class PurchaseOrderLineIn(APIModel):
    itemDescription: str = Field(min_length=1, max_length=500)
    vehicleId: int | None = None
    qty: Decimal = Field(gt=0)
    rate: Decimal = Field(ge=0)
    unitId: int = 1


class PurchaseOrderIn(APIModel):
    voucherTypeId: int
    voucherNo: str | None = None
    date: datetime
    ledgerId: int
    dueDate: datetime | None = None
    employeeId: int | None = None
    exchangeRateId: int = 1
    cancelled: bool = False
    narration: str | None = None
    lines: list[PurchaseOrderLineIn] = Field(min_length=1)
