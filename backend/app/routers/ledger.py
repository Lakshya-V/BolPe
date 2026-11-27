import sqlite3
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query

from app import database
from app.auth import require_account
from app.schemas import LedgerCreate

router = APIRouter(prefix="/api/ledger", tags=["ledger"])


def _entry(row: sqlite3.Row) -> dict[str, object]:
    return {
        "id": row["id"],
        "direction": row["direction"],
        "amount_paise": row["amount_paise"],
        "description": row["description"],
        "created_at": row["created_at"],
        "reverses_id": row["reverses_id"],
    }


@router.get("")
def list_entries(
    limit: int = Query(default=50, ge=1, le=200),
    account: sqlite3.Row = Depends(require_account),
) -> list[dict[str, object]]:
    with database.connect() as connection:
        rows = connection.execute(
            """SELECT id, direction, amount_paise, description, created_at, reverses_id
               FROM ledger_entries WHERE account_id = ?
               ORDER BY created_at DESC, rowid DESC LIMIT ?""",
            (account["id"], limit),
        ).fetchall()
    return [_entry(row) for row in rows]


@router.post("")
def create_entry(body: LedgerCreate, account: sqlite3.Row = Depends(require_account)) -> dict[str, object]:
    entry_id = str(uuid.uuid4())
    created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with database.connect() as connection:
        connection.execute(
            """INSERT INTO ledger_entries
               (id, account_id, direction, amount_paise, description, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (entry_id, account["id"], body.direction, body.amount_paise, body.description.strip(), created_at),
        )
        row = connection.execute(
            "SELECT id, direction, amount_paise, description, created_at, reverses_id FROM ledger_entries WHERE id = ?",
            (entry_id,),
        ).fetchone()
    return _entry(row)


@router.post("/{entry_id}/undo")
def undo_entry(entry_id: str, account: sqlite3.Row = Depends(require_account)) -> dict[str, object]:
    reversal_id = str(uuid.uuid4())
    created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:
        with database.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            original = connection.execute(
                """SELECT id, direction, amount_paise, description FROM ledger_entries
                   WHERE id = ? AND account_id = ? AND reverses_id IS NULL""",
                (entry_id, account["id"]),
            ).fetchone()
            if original is None:
                raise HTTPException(status_code=404, detail="Entry not found or cannot be undone")
            existing = connection.execute(
                "SELECT 1 FROM ledger_entries WHERE reverses_id = ?", (entry_id,)
            ).fetchone()
            if existing:
                raise HTTPException(status_code=409, detail="Entry has already been undone")
            reverse_direction = "out" if original["direction"] == "in" else "in"
            connection.execute(
                """INSERT INTO ledger_entries
                   (id, account_id, direction, amount_paise, description, created_at, reverses_id)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    reversal_id,
                    account["id"],
                    reverse_direction,
                    original["amount_paise"],
                    f"Undo: {original['description']}"[:240],
                    created_at,
                    entry_id,
                ),
            )
            row = connection.execute(
                "SELECT id, direction, amount_paise, description, created_at, reverses_id FROM ledger_entries WHERE id = ?",
                (reversal_id,),
            ).fetchone()
    except sqlite3.IntegrityError as error:
        raise HTTPException(status_code=409, detail="Entry has already been undone") from error
    return _entry(row)
