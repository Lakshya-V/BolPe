"""Low-level ledger writes. Callers must already hold a write transaction."""

import sqlite3
import uuid
from datetime import datetime

from app import limits, timeutil


def insert_group(
    connection: sqlite3.Connection,
    shop_id: int,
    customer_id: int | None,
    lines: list[dict],
    created_at: datetime,
) -> str:
    """Insert all lines under one shared group_id and update balance + stats.

    `customer_id` is None only for cash sales, which never touch a customer balance.
    """
    group_id = uuid.uuid4().hex
    created = timeutil.to_iso(created_at)
    day = timeutil.ist_day(created_at)
    total = 0
    for line in lines:
        deducted, epoch = _deduct_stock(connection, shop_id, line)
        connection.execute(
            """INSERT INTO ledger_entries
               (shop_id, customer_id, group_id, entry_type, amount_paise, item_id,
                quantity_milli, estimated_cost_paise, description, created_at,
                stock_deducted_milli, stock_epoch)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                shop_id,
                customer_id,
                group_id,
                line["entry_type"],
                line["amount_paise"],
                line.get("item_id"),
                line.get("quantity_milli"),
                line.get("estimated_cost_paise"),
                line.get("description", ""),
                created,
                deducted,
                epoch,
            ),
        )
        total += line["amount_paise"]
        _apply_stats(connection, shop_id, day, line, sign=1)
    if customer_id is not None:
        _bump_balance(connection, shop_id, customer_id, total, created)
    return group_id


def reverse_group(
    connection: sqlite3.Connection, shop_id: int, group_id: str, now: datetime
) -> tuple[str, int | None]:
    """Append compensating reversal rows for every row in group_id. Returns (new group, customer)."""
    rows = connection.execute(
        """SELECT id, customer_id, entry_type, amount_paise, item_id, quantity_milli,
                  estimated_cost_paise, description, created_at, stock_deducted_milli, stock_epoch
           FROM ledger_entries WHERE shop_id = ? AND group_id = ? ORDER BY id""",
        (shop_id, group_id),
    ).fetchall()
    reversal_group = uuid.uuid4().hex
    created = timeutil.to_iso(now)
    customer_id = rows[0]["customer_id"]
    total = 0
    for row in rows:
        connection.execute(
            """INSERT INTO ledger_entries
               (shop_id, customer_id, group_id, entry_type, amount_paise, item_id, quantity_milli,
                estimated_cost_paise, description, reversal_of_id, created_at)
               VALUES (?, ?, ?, 'reversal', ?, ?, ?, ?, ?, ?, ?)""",
            (
                shop_id,
                customer_id,
                reversal_group,
                -row["amount_paise"],
                row["item_id"],
                -row["quantity_milli"] if row["quantity_milli"] is not None else None,
                -row["estimated_cost_paise"] if row["estimated_cost_paise"] is not None else None,
                f"Undo: {row['description']}"[:240],
                row["id"],
                created,
            ),
        )
        total -= row["amount_paise"]
        _restore_stock(connection, shop_id, row)
        # Net the stats out on the original entry's day.
        _apply_stats(connection, shop_id, timeutil.ist_day(timeutil.parse_iso(row["created_at"])), dict(row), sign=-1)
    if customer_id is not None:
        _bump_balance(connection, shop_id, customer_id, total, created)
    return reversal_group, customer_id


def _deduct_stock(connection: sqlite3.Connection, shop_id: int, line: dict) -> tuple[int | None, int | None]:
    """Take a sale off the shelf for tracked items, never below zero."""
    if (line["entry_type"] not in ("credit_sale", "cash_sale")
            or line.get("item_id") is None or not line.get("quantity_milli")):
        return None, None
    item = connection.execute(
        "SELECT stock_milli, stock_epoch FROM items WHERE id = ? AND shop_id = ?",
        (line["item_id"], shop_id)).fetchone()
    if item is None or item["stock_milli"] is None:  # untracked
        return None, None
    deducted = min(item["stock_milli"], line["quantity_milli"])
    connection.execute(
        "UPDATE items SET stock_milli = stock_milli - ? WHERE id = ? AND shop_id = ?",
        (deducted, line["item_id"], shop_id))
    return deducted, item["stock_epoch"]


def _restore_stock(connection: sqlite3.Connection, shop_id: int, row: sqlite3.Row) -> None:
    """Give back exactly what was deducted, unless the count was reset or untracked since."""
    if not row["stock_deducted_milli"]:
        return
    connection.execute(
        """UPDATE items SET stock_milli = MIN(stock_milli + ?, ?)
           WHERE id = ? AND shop_id = ? AND stock_milli IS NOT NULL AND stock_epoch = ?""",
        (row["stock_deducted_milli"], limits.MAX_STOCK_MILLI, row["item_id"], shop_id, row["stock_epoch"]))


def balance_mismatches(connection: sqlite3.Connection, shop_id: int) -> list[sqlite3.Row]:
    return connection.execute(
        """SELECT c.id, c.balance_paise, COALESCE(SUM(le.amount_paise), 0) AS ledger_paise
           FROM customers c
           LEFT JOIN ledger_entries le ON le.customer_id = c.id AND le.shop_id = c.shop_id
           WHERE c.shop_id = ?
           GROUP BY c.id
           HAVING c.balance_paise <> COALESCE(SUM(le.amount_paise), 0)""",
        (shop_id,),
    ).fetchall()


def _bump_balance(connection: sqlite3.Connection, shop_id: int, customer_id: int, delta: int, now_iso: str) -> None:
    cursor = connection.execute(
        "UPDATE customers SET balance_paise = balance_paise + ?, updated_at = ? WHERE id = ? AND shop_id = ?",
        (delta, now_iso, customer_id, shop_id),
    )
    if cursor.rowcount != 1:
        raise LookupError("Customer not found for this shop")


def _apply_stats(connection: sqlite3.Connection, shop_id: int, day: str, line: dict, sign: int) -> None:
    entry_type = line["entry_type"]
    amount = line["amount_paise"]
    if entry_type in ("credit_sale", "cash_sale"):
        cost = line.get("estimated_cost_paise")
        sales = amount * sign
        costed = amount * sign if cost is not None else 0
        cost_delta = (cost or 0) * sign
        credit = sales if entry_type == "credit_sale" else 0
        cash = sales if entry_type == "cash_sale" else 0
        connection.execute(
            """INSERT INTO daily_summaries
               (shop_id, day, credit_sales_paise, cash_sales_paise, costed_sales_paise,
                estimated_cost_paise, entry_count)
               VALUES (?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT (shop_id, day) DO UPDATE SET
                 credit_sales_paise = credit_sales_paise + excluded.credit_sales_paise,
                 cash_sales_paise = cash_sales_paise + excluded.cash_sales_paise,
                 costed_sales_paise = costed_sales_paise + excluded.costed_sales_paise,
                 estimated_cost_paise = estimated_cost_paise + excluded.estimated_cost_paise,
                 entry_count = entry_count + excluded.entry_count""",
            (shop_id, day, credit, cash, costed, cost_delta, sign),
        )
        if line.get("item_id") is not None:
            connection.execute(
                """INSERT INTO item_stats
                   (shop_id, item_id, quantity_milli, sales_paise, costed_sales_paise,
                    estimated_cost_paise, sale_count)
                   VALUES (?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT (shop_id, item_id) DO UPDATE SET
                     quantity_milli = quantity_milli + excluded.quantity_milli,
                     sales_paise = sales_paise + excluded.sales_paise,
                     costed_sales_paise = costed_sales_paise + excluded.costed_sales_paise,
                     estimated_cost_paise = estimated_cost_paise + excluded.estimated_cost_paise,
                     sale_count = sale_count + excluded.sale_count""",
                (shop_id, line["item_id"], (line.get("quantity_milli") or 0) * sign, sales, costed, cost_delta, sign),
            )
    elif entry_type == "payment_received":
        connection.execute(
            """INSERT INTO daily_summaries (shop_id, day, payments_paise, entry_count)
               VALUES (?, ?, ?, ?)
               ON CONFLICT (shop_id, day) DO UPDATE SET
                 payments_paise = payments_paise + excluded.payments_paise,
                 entry_count = entry_count + excluded.entry_count""",
            (shop_id, day, -amount * sign, sign),
        )
