"""tbl_TransactionHistory: the desktop app's AddTransactionHistory audit trail."""
from datetime import datetime

from sqlalchemy import insert
from sqlalchemy.orm import Session

from app.db.models import t_tbl_TransactionHistory
from app.shared.money import q


def record(db: Session, task: str, *, amount, voucher_type_id: int, voucher_no: str, user_id: int) -> None:
    db.execute(insert(t_tbl_TransactionHistory).values(
        taskName=task, amount=q(amount), voucherTypeId=voucher_type_id, voucherNo=voucher_no,
        updatedBy=user_id, updatedOn=datetime.now(),
    ))
