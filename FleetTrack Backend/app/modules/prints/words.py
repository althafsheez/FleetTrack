"""Amounts in words for printed vouchers (the desktop app's NumToText)."""
from decimal import ROUND_HALF_UP, Decimal

_ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve",
         "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"]
_TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]
_SCALES = [(10**9, "Billion"), (10**6, "Million"), (1000, "Thousand"), (100, "Hundred")]


def _words(n: int) -> str:
    if n < 20:
        return _ONES[n]
    if n < 100:
        return (_TENS[n // 10] + (" " + _ONES[n % 10] if n % 10 else "")).strip()
    for size, name in _SCALES:
        if n >= size:
            rest = n % size
            return f"{_words(n // size)} {name}" + (f" {_words(rest)}" if rest else "")
    return ""


def amount_in_words(amount, currency: str = "Dirhams", subunit: str = "Fils") -> str:
    value = Decimal(amount or 0).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    whole, fraction = int(abs(value)), int((abs(value) * 100) % 100)
    text = f"{currency} {_words(whole) or 'Zero'}"
    if fraction:
        text += f" and {subunit} {_words(fraction)}"
    return f"{'Minus ' if value < 0 else ''}{text} Only"
