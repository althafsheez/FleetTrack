"""Decimal helpers. The legacy schema stores amounts as decimal(18,5)."""
from decimal import ROUND_HALF_UP, Decimal

ZERO = Decimal("0")
AMOUNT_PLACES = Decimal("0.00001")


def d(value) -> Decimal:
    if value is None:
        return ZERO
    return value if isinstance(value, Decimal) else Decimal(str(value))


def q(value) -> Decimal:
    """Quantize to the schema's 5 decimal places."""
    return d(value).quantize(AMOUNT_PLACES, rounding=ROUND_HALF_UP)


def round2(value) -> Decimal:
    return d(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
