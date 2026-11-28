"""Opt-in per-item stock. `items.stock_milli` NULL means the item is not tracked.

Quantities are integer thousandths of the item's unit. Sales deduct inside the commit
transaction (see ledger_store); the functions here cover manual and voice stock changes.
`stock_epoch` increases whenever the count is overwritten or tracking is switched off, so an
undo never adds an old deduction on top of a freshly counted shelf.
"""

import sqlite3

from fastapi import HTTPException

from app import limits
from app.money import UNIT_LABEL, format_qty

_COLUMNS = "id, name, unit, unit_price_paise, cost_price_paise, stock_milli, low_stock_threshold_milli"


def is_low(stock_milli: int | None, threshold_milli: int | None) -> bool:
    if stock_milli is None:
        return False
    return stock_milli <= (limits.LOW_STOCK_THRESHOLD_MILLI if threshold_milli is None else threshold_milli)


def _view(row: sqlite3.Row) -> dict:
    item = dict(row)
    item["is_tracked"] = item["stock_milli"] is not None
    item["is_low_stock"] = is_low(item["stock_milli"], item["low_stock_threshold_milli"])
    return item


def list_items(conn: sqlite3.Connection, shop_id: int) -> list[dict]:
    return [_view(r) for r in conn.execute(f"SELECT {_COLUMNS} FROM items WHERE shop_id = ? ORDER BY id", (shop_id,))]


def get_item(conn: sqlite3.Connection, shop_id: int, item_id: int) -> dict:
    row = conn.execute(f"SELECT {_COLUMNS} FROM items WHERE id = ? AND shop_id = ?", (item_id, shop_id)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Item not found")
    return _view(row)


def low_stock_items(conn: sqlite3.Connection, shop_id: int) -> list[dict]:
    return [i for i in list_items(conn, shop_id) if i["is_low_stock"]]


def set_stock(conn: sqlite3.Connection, shop_id: int, item_id: int, stock_milli: int | None) -> None:
    """Overwrite the count (enables tracking), or pass None to stop tracking. Needs a write tx."""
    conn.execute(
        "UPDATE items SET stock_milli = ?, stock_epoch = stock_epoch + 1 WHERE id = ? AND shop_id = ?",
        (stock_milli, item_id, shop_id))


def add_stock(conn: sqlite3.Connection, shop_id: int, item_id: int, quantity_milli: int) -> None:
    """Add to the shelf; an untracked item starts being tracked at this quantity. Needs a write tx."""
    current = get_item(conn, shop_id, item_id)["stock_milli"] or 0
    if current + quantity_milli > limits.MAX_STOCK_MILLI:
        raise HTTPException(status_code=422, detail="Stock quantity is too large")
    conn.execute("UPDATE items SET stock_milli = ? WHERE id = ? AND shop_id = ?",
                 (current + quantity_milli, item_id, shop_id))


def quantity_text(milli: int, unit: str) -> str:
    return f"{format_qty(milli)} {UNIT_LABEL[unit]}"
