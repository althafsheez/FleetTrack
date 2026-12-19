from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import Field, model_validator

from app.shared.schemas import APIModel

Money = Decimal


class AllocationIn(APIModel):
    """One bill reference for a party line (the desktop app's Party Balance popup)."""
    referenceType: Literal["New", "Against", "OnAccount"]
    amount: Money = Field(gt=0)
    againstVoucherTypeId: int | None = Field(default=None, description="Against: voucher type of the bill settled")
    againstVoucherNo: str | None = Field(default=None, description="Against: voucherNo of the bill settled")
    creditPeriod: int = Field(default=0, ge=0)
    contractId: int | None = Field(default=None, description="Rental contract the amount relates to")

    @model_validator(mode="after")
    def _against_needs_source(self):
        if self.referenceType == "Against" and not (self.againstVoucherTypeId and self.againstVoucherNo):
            raise ValueError("Against allocations need againstVoucherTypeId and againstVoucherNo")
        return self


class _Header(APIModel):
    voucherTypeId: int
    voucherNo: str | None = Field(default=None, description="Only for voucher types with manual numbering")
    date: datetime
    narration: str | None = Field(default=None, max_length=1000)


def _cheque_complete(line):
    if line.chequeNo and not line.chequeDate:
        raise ValueError("chequeDate is required with chequeNo")
    return line


def _unique_ledgers(lines):
    ids = [l.ledgerId for l in lines]
    if len(ids) != len(set(ids)):
        raise ValueError("Each ledger can appear only once per voucher")


def _unique_bills(lines):
    for line in lines:
        keys = [(a.againstVoucherTypeId, a.againstVoucherNo) for a in line.allocations if a.referenceType == "Against"]
        if len(keys) != len(set(keys)):
            raise ValueError("The same bill is allocated twice")


class CashLineIn(APIModel):
    ledgerId: int
    amount: Money = Field(gt=0)
    exchangeRateId: int = 1
    chequeNo: str | None = Field(default=None, max_length=50)
    chequeDate: datetime | None = None
    vehicleId: int | None = None
    allocations: list[AllocationIn] = []

    @model_validator(mode="after")
    def _checks(self):
        _cheque_complete(self)
        if self.allocations and sum(a.amount for a in self.allocations) != self.amount:
            raise ValueError("Bill allocations must add up to the line amount")
        return self


class CashVoucherIn(_Header):
    """Payment or receipt voucher. ``ledgerId`` is the cash/bank account paid from / received into."""
    ledgerId: int
    post: bool = Field(default=True, description="False saves a draft that touches no ledgers until posted")
    lines: list[CashLineIn] = Field(min_length=1)

    @model_validator(mode="after")
    def _checks(self):
        _unique_ledgers(self.lines)
        _unique_bills(self.lines)
        if any(l.ledgerId == self.ledgerId for l in self.lines):
            raise ValueError("The cash/bank account cannot also be a line ledger")
        return self


class JournalLineIn(APIModel):
    ledgerId: int
    debit: Money = Field(default=Decimal("0"), ge=0)
    credit: Money = Field(default=Decimal("0"), ge=0)
    exchangeRateId: int = 1
    chequeNo: str | None = None
    chequeDate: datetime | None = None
    vehicleId: int | None = None
    narration: str | None = None
    allocations: list[AllocationIn] = []

    @model_validator(mode="after")
    def _one_side(self):
        if (self.debit > 0) == (self.credit > 0):
            raise ValueError("Each line needs either a debit or a credit amount")
        if self.allocations and sum(a.amount for a in self.allocations) != (self.debit or self.credit):
            raise ValueError("Bill allocations must add up to the line amount")
        return _cheque_complete(self)


class JournalVoucherIn(_Header):
    lines: list[JournalLineIn] = Field(min_length=2)

    @model_validator(mode="after")
    def _balanced(self):
        if sum(l.debit for l in self.lines) != sum(l.credit for l in self.lines):
            raise ValueError("Total debit must equal total credit")
        _unique_bills(self.lines)
        return self


class ContraLineIn(APIModel):
    ledgerId: int
    amount: Money = Field(gt=0)
    exchangeRateId: int = 1
    chequeNo: str | None = None
    chequeDate: datetime | None = None

    _c = model_validator(mode="after")(_cheque_complete)


class ContraVoucherIn(_Header):
    ledgerId: int = Field(description="Cash/bank account on the master side")
    type: Literal["Deposit", "Withdraw"] = Field(
        description="Deposit: the master account is debited; Withdraw: it is credited")
    lines: list[ContraLineIn] = Field(min_length=1)

    @model_validator(mode="after")
    def _checks(self):
        _unique_ledgers(self.lines)
        if any(l.ledgerId == self.ledgerId for l in self.lines):
            raise ValueError("The master account cannot also be a line account")
        return self


class PdcIn(_Header):
    ledgerId: int = Field(description="Party (supplier for payable, customer for receivable)")
    bankId: int = Field(description="Bank the cheque is drawn on / will be deposited in")
    amount: Money = Field(gt=0)
    chequeNo: str = Field(min_length=1, max_length=50)
    chequeDate: datetime
    allocations: list[AllocationIn] = []

    @model_validator(mode="after")
    def _alloc(self):
        if self.allocations and sum(a.amount for a in self.allocations) != self.amount:
            raise ValueError("Bill allocations must add up to the cheque amount")
        return self


class PdcClearanceIn(_Header):
    pdcType: Literal["PDC Payable", "PDC Receivable"]
    pdcMasterId: int = Field(description="pdcPayableMasterId / pdcReceivableMasterId")
    status: Literal["Cleared", "Bounced"]
