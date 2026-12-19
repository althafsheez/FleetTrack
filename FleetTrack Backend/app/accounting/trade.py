"""Line arithmetic shared by sales and purchase documents.

    gross  = qty × rate
    net    = gross − discount
    tax    = net × tax rate %          (only when the voucher type is tax-applicable)
    amount = net + tax
    master: totalAmount = Σ net, taxAmount = Σ tax, grandTotal = totalAmount + taxAmount − billDiscount
"""
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy.orm import Session

from app.core.config import get_legacy_ids
from app.core.exceptions import BusinessRuleError, NotFound
from app.db.models import Tax
from app.shared.money import ZERO, d, q, round2


@dataclass
class Totals:
    lines: list[dict]
    totalAmount: Decimal
    taxAmount: Decimal
    billDiscount: Decimal
    grandTotal: Decimal
    tax_by_id: dict[int, Decimal] = field(default_factory=dict)


def compute(db: Session, lines, *, bill_discount=ZERO, tax_applicable: bool = True) -> Totals:
    none_tax = get_legacy_ids().tax_none
    rows, tax_by_id = [], defaultdict(lambda: ZERO)
    total = tax_total = ZERO
    for line in lines:
        gross = q(d(line.qty) * d(line.rate))
        discount = q(getattr(line, "discount", ZERO) or ZERO)
        if discount > gross:
            raise BusinessRuleError("A line discount cannot exceed the line value")
        net = gross - discount
        tax_id = getattr(line, "taxId", None) or none_tax
        tax_amount = ZERO
        if tax_applicable and tax_id != none_tax:
            tax = db.get(Tax, tax_id)
            if tax is None:
                raise NotFound(f"Tax {tax_id} not found")
            if tax.isActive is False:
                raise BusinessRuleError(f"Tax '{tax.taxName}' is inactive")
            tax_amount = round2(net * d(tax.rate) / 100)
            tax_by_id[tax_id] += tax_amount
        elif not tax_applicable:
            tax_id = none_tax
        rows.append({"gross": gross, "discount": discount, "net": net, "taxId": tax_id, "taxAmount": tax_amount,
                     "amount": net + tax_amount})
        total += net
        tax_total += tax_amount
    bill_discount = q(bill_discount)
    if bill_discount > total + tax_total:
        raise BusinessRuleError("The bill discount cannot exceed the invoice value")
    return Totals(rows, total, tax_total, bill_discount, total + tax_total - bill_discount, dict(tax_by_id))
