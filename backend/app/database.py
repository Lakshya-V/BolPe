"""SQLite connection, schema, and boot-time seeding.

Money convention: `ledger_entries.amount_paise` is signed from the shop's point of view
of what the customer owes:
  credit_sale       > 0  (customer owes more)
  payment_received  < 0  (customer owes less)
  reversal          = -(original amount), linked by reversal_of_id
So `customers.balance_paise == SUM(ledger_entries.amount_paise)` for every customer,
and a negative balance is an advance.
"""

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from collections.abc import Generator

from app import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS shops (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    owner_name TEXT NOT NULL,
    pin_hash TEXT NOT NULL,
    upi_id TEXT,
    failed_pin_attempts INTEGER NOT NULL DEFAULT 0,
    pin_locked_until TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS customers (
    id INTEGER PRIMARY KEY,
    shop_id INTEGER NOT NULL REFERENCES shops(id),
    name TEXT NOT NULL,
    phone TEXT,
    house TEXT,
    tag TEXT,
    is_doorstep INTEGER NOT NULL DEFAULT 0 CHECK (is_doorstep IN (0, 1)),
    balance_paise INTEGER NOT NULL DEFAULT 0,
    is_deleted INTEGER NOT NULL DEFAULT 0 CHECK (is_deleted IN (0, 1)),
    last_reminded_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS customers_shop ON customers(shop_id, is_deleted, name);

CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY,
    shop_id INTEGER NOT NULL REFERENCES shops(id),
    name TEXT NOT NULL,
    aliases TEXT NOT NULL DEFAULT '',
    unit TEXT NOT NULL CHECK (unit IN ('kg', 'l', 'pc')),
    unit_price_paise INTEGER CHECK (unit_price_paise IS NULL OR unit_price_paise > 0),
    cost_price_paise INTEGER CHECK (cost_price_paise IS NULL OR cost_price_paise >= 0),
    UNIQUE (shop_id, name)
);

CREATE TABLE IF NOT EXISTS pending_entries (
    id INTEGER PRIMARY KEY,
    shop_id INTEGER NOT NULL REFERENCES shops(id),
    idempotency_key TEXT NOT NULL UNIQUE,
    draft_json TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'committed', 'cancelled')),
    group_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ledger_entries (
    id INTEGER PRIMARY KEY,
    shop_id INTEGER NOT NULL REFERENCES shops(id),
    customer_id INTEGER NOT NULL REFERENCES customers(id),
    group_id TEXT NOT NULL,
    entry_type TEXT NOT NULL CHECK (entry_type IN ('credit_sale', 'payment_received', 'reversal')),
    amount_paise INTEGER NOT NULL,
    item_id INTEGER REFERENCES items(id),
    quantity_milli INTEGER,
    estimated_cost_paise INTEGER,
    description TEXT NOT NULL DEFAULT '',
    reversal_of_id INTEGER UNIQUE REFERENCES ledger_entries(id),
    created_at TEXT NOT NULL,
    CHECK (
        (entry_type = 'credit_sale' AND amount_paise > 0 AND reversal_of_id IS NULL)
        OR (entry_type = 'payment_received' AND amount_paise < 0 AND reversal_of_id IS NULL)
        OR (entry_type = 'reversal' AND amount_paise <> 0 AND reversal_of_id IS NOT NULL)
    )
);
CREATE INDEX IF NOT EXISTS ledger_customer ON ledger_entries(shop_id, customer_id, created_at);
CREATE INDEX IF NOT EXISTS ledger_group ON ledger_entries(shop_id, group_id);

CREATE TABLE IF NOT EXISTS daily_summaries (
    shop_id INTEGER NOT NULL REFERENCES shops(id),
    day TEXT NOT NULL,
    credit_sales_paise INTEGER NOT NULL DEFAULT 0,
    payments_paise INTEGER NOT NULL DEFAULT 0,
    costed_sales_paise INTEGER NOT NULL DEFAULT 0,
    estimated_cost_paise INTEGER NOT NULL DEFAULT 0,
    entry_count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (shop_id, day)
);

CREATE TABLE IF NOT EXISTS item_stats (
    shop_id INTEGER NOT NULL REFERENCES shops(id),
    item_id INTEGER NOT NULL REFERENCES items(id),
    quantity_milli INTEGER NOT NULL DEFAULT 0,
    sales_paise INTEGER NOT NULL DEFAULT 0,
    costed_sales_paise INTEGER NOT NULL DEFAULT 0,
    estimated_cost_paise INTEGER NOT NULL DEFAULT 0,
    sale_count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (shop_id, item_id)
);
"""


@contextmanager
def connect() -> Generator[sqlite3.Connection]:
    """Autocommit connection; use `write_tx` for atomic writes."""
    path = Path(config.DATABASE_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=5, isolation_level=None, check_same_thread=False)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL;")
    connection.execute("PRAGMA foreign_keys=ON;")
    connection.execute("PRAGMA busy_timeout=5000;")
    try:
        yield connection
    finally:
        connection.close()


@contextmanager
def write_tx(connection: sqlite3.Connection) -> Generator[sqlite3.Connection]:
    connection.execute("BEGIN IMMEDIATE")
    try:
        yield connection
    except BaseException:
        connection.execute("ROLLBACK")
        raise
    connection.execute("COMMIT")


def _migrate(connection: sqlite3.Connection) -> None:
    """Additive column migrations for databases created by earlier builds."""
    columns = {row["name"] for row in connection.execute("PRAGMA table_info(customers)")}
    if "last_reminded_at" not in columns:
        connection.execute("ALTER TABLE customers ADD COLUMN last_reminded_at TEXT")


def initialize_db() -> None:
    from app import seed  # local import avoids a cycle

    with connect() as connection:
        connection.executescript(SCHEMA)
        with write_tx(connection):
            _migrate(connection)
            if connection.execute("SELECT 1 FROM shops LIMIT 1").fetchone() is None:
                seed.seed_demo_shop(connection)
