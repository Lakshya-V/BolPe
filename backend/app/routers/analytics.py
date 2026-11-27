import sqlite3

from fastapi import APIRouter, Depends

from app import database
from app.auth import require_account

router = APIRouter(prefix="/api/analytics", tags=["analytics"])


@router.get("/summary")
def summary(account: sqlite3.Row = Depends(require_account)) -> dict[str, int]:
    with database.connect() as connection:
        totals = connection.execute(
            """SELECT
                 COALESCE(SUM(CASE WHEN direction = 'in' THEN amount_paise ELSE 0 END), 0) AS money_in,
                 COALESCE(SUM(CASE WHEN direction = 'out' THEN amount_paise ELSE 0 END), 0) AS money_out,
                 COUNT(*) AS entry_count
               FROM ledger_entries WHERE account_id = ?""",
            (account["id"],),
        ).fetchone()
    return {
        "money_in_paise": totals["money_in"],
        "money_out_paise": totals["money_out"],
        "balance_paise": totals["money_in"] - totals["money_out"],
        "entry_count": totals["entry_count"],
    }
