from decimal import Decimal

from sqlalchemy.orm import Session

from app.core.exceptions import NotFound
from app.db.models import ExchangeRate
from app.shared.money import d


def rate_of(db: Session, exchange_rate_id: int | None) -> Decimal:
    """Exchange rate to the company currency. Rows without a rate behave as 1 (base currency)."""
    if not exchange_rate_id:
        return Decimal("1")
    row = db.get(ExchangeRate, exchange_rate_id)
    if row is None:
        raise NotFound(f"Exchange rate {exchange_rate_id} not found")
    return d(row.rate) or Decimal("1")
