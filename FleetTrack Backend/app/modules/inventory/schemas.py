from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import Field, model_validator

from app.shared.schemas import APIModel


class UnitConversionIn(APIModel):
    unitId: int
    conversionRate: Decimal = Field(gt=0, description="How many of this unit make one base unit")
    quantities: str | None = None


class OpeningStockIn(APIModel):
    qty: Decimal = Field(gt=0)
    rate: Decimal = Field(ge=0)
    godownId: int | None = None
    rackId: int | None = None
    batchId: int | None = None


class ProductIn(APIModel):
    productCode: str = Field(min_length=1, max_length=100)
    productName: str = Field(min_length=1, max_length=300)
    groupId: int = 1
    brandId: int | None = None
    unitId: int = 1
    sizeId: int | None = None
    modelNoId: int | None = None
    taxId: int | None = None
    taxapplicableOn: Literal["MRP", "Rate"] | None = "Rate"
    purchaseRate: Decimal = Field(default=Decimal("0"), ge=0)
    salesRate: Decimal = Field(default=Decimal("0"), ge=0)
    mrp: Decimal = Field(default=Decimal("0"), ge=0)
    minimumStock: Decimal = Field(default=Decimal("0"), ge=0)
    maximumStock: Decimal = Field(default=Decimal("0"), ge=0)
    reorderLevel: Decimal = Field(default=Decimal("0"), ge=0)
    godownId: int | None = 1
    rackId: int | None = 1
    isallowBatch: bool = False
    ismultipleunit: bool = False
    isActive: bool = True
    isInventoryItem: bool = True
    partNo: str | None = None
    narration: str | None = None
    units: list[UnitConversionIn] = Field(default=[], description="Extra units besides the base unit")
    openingStock: list[OpeningStockIn] = Field(default=[], description="Posted as an Opening Stock voucher")


class UnitConversionOut(APIModel):
    unitconversionId: int
    unitId: int | None
    unitName: str | None = None
    conversionRate: Decimal | None
    quantities: str | None = None


class ProductOut(APIModel):
    productId: int
    productCode: str | None
    productName: str | None
    groupId: int | None
    groupName: str | None = None
    brandId: int | None = None
    unitId: int | None
    unitName: str | None = None
    sizeId: int | None = None
    modelNoId: int | None = None
    taxId: int | None = None
    taxapplicableOn: str | None = None
    purchaseRate: Decimal | None = None
    salesRate: Decimal | None = None
    mrp: Decimal | None = None
    minimumStock: Decimal | None = None
    maximumStock: Decimal | None = None
    reorderLevel: Decimal | None = None
    godownId: int | None = None
    rackId: int | None = None
    isallowBatch: bool | None = None
    ismultipleunit: bool | None = None
    isActive: bool | None = None
    isInventoryItem: bool | None = None
    partNo: str | None = None
    narration: str | None = None
    stockOnHand: Decimal | None = None
    units: list[UnitConversionOut] = []


class StockByGodown(APIModel):
    godownId: int | None
    godownName: str | None
    batchId: int | None
    batchNo: str | None
    qty: Decimal


class StockLineIn(APIModel):
    productId: int
    qty: Decimal = Field(gt=0)
    rate: Decimal = Field(default=Decimal("0"), ge=0)
    unitId: int | None = None
    batchId: int | None = None
    godownId: int | None = None
    rackId: int | None = None


class StockJournalLineIn(StockLineIn):
    consumptionOrProduction: Literal["Consumption", "Production"]
    vehicleId: int | None = None


class StockJournalIn(APIModel):
    voucherTypeId: int
    voucherNo: str | None = None
    date: datetime
    narration: str | None = None
    additionalCost: Decimal = Field(default=Decimal("0"), ge=0)
    lines: list[StockJournalLineIn] = Field(min_length=1)


class PhysicalStockLineIn(StockLineIn):
    qty: Decimal = Field(ge=0, description="Counted quantity")


class PhysicalStockIn(APIModel):
    voucherTypeId: int
    voucherNo: str | None = None
    date: datetime
    narration: str | None = None
    lines: list[PhysicalStockLineIn] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique(self):
        keys = [(l.productId, l.godownId, l.batchId) for l in self.lines]
        if len(keys) != len(set(keys)):
            raise ValueError("Each product/godown/batch can be counted once per voucher")
        return self
