"""SQLite connection, schema, and boot-time seeding.

Money convention: `ledger_entries.amount_paise` is signed from the shop's point of view
of what the customer owes:
  credit_sale       > 0  (customer owes more)
  payment_received  < 0  (customer owes less)
  reversal          = -(original amount), linked by reversal_of_id
  cash_sale         > 0  (paid on the spot; customer_id is NULL, so no balance moves)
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
    voice_gender TEXT NOT NULL DEFAULT 'female' CHECK (voice_gender IN ('female', 'male')),
    preferred_language TEXT NOT NULL DEFAULT 'auto'
        CHECK (preferred_language IN ('auto', 'en-IN', 'hi-IN', 'ta-IN')),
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
    stock_milli INTEGER CHECK (stock_milli IS NULL OR stock_milli >= 0),  -- NULL = untracked
    low_stock_threshold_milli INTEGER DEFAULT 5000,
    stock_epoch INTEGER NOT NULL DEFAULT 0,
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


CREATE TABLE IF NOT EXISTS daily_summaries (
    shop_id INTEGER NOT NULL REFERENCES shops(id),
    day TEXT NOT NULL,
    credit_sales_paise INTEGER NOT NULL DEFAULT 0,
    cash_sales_paise INTEGER NOT NULL DEFAULT 0,
    payments_paise INTEGER NOT NULL DEFAULT 0,
    costed_sales_paise INTEGER NOT NULL DEFAULT 0,
    estimated_cost_paise INTEGER NOT NULL DEFAULT 0,
    entry_count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (shop_id, day)
);

CREATE TABLE IF NOT EXISTS api_usage (
    shop_id INTEGER NOT NULL REFERENCES shops(id),
    day TEXT NOT NULL,  -- IST date
    calls INTEGER NOT NULL DEFAULT 0,
    limit_warned INTEGER NOT NULL DEFAULT 0,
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

LEDGER_TABLE = """
CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY,
    shop_id INTEGER NOT NULL REFERENCES shops(id),
    customer_id INTEGER REFERENCES customers(id),
    group_id TEXT NOT NULL,
    entry_type TEXT NOT NULL
        CHECK (entry_type IN ('credit_sale', 'payment_received', 'cash_sale', 'reversal')),
    amount_paise INTEGER NOT NULL,
    item_id INTEGER REFERENCES items(id),
    quantity_milli INTEGER,
    estimated_cost_paise INTEGER,
    description TEXT NOT NULL DEFAULT '',
    reversal_of_id INTEGER UNIQUE REFERENCES ledger_entries(id),
    created_at TEXT NOT NULL,
    stock_deducted_milli INTEGER,  -- what this sale actually took off the shelf
    stock_epoch INTEGER,
    CHECK (
        (entry_type = 'credit_sale' AND amount_paise > 0 AND reversal_of_id IS NULL
            AND customer_id IS NOT NULL)
        OR (entry_type = 'payment_received' AND amount_paise < 0 AND reversal_of_id IS NULL
            AND customer_id IS NOT NULL)
        OR (entry_type = 'cash_sale' AND amount_paise > 0 AND reversal_of_id IS NULL
            AND customer_id IS NULL)
        OR (entry_type = 'reversal' AND amount_paise <> 0 AND reversal_of_id IS NOT NULL)
    )
)
"""

LEDGER_INDEXES = (
    "CREATE INDEX IF NOT EXISTS ledger_customer ON ledger_entries(shop_id, customer_id, created_at)",
    "CREATE INDEX IF NOT EXISTS ledger_group ON ledger_entries(shop_id, group_id)",
)
_LEDGER_COLUMNS = (
    "id, shop_id, customer_id, group_id, entry_type, amount_paise, item_id, quantity_milli, "
    "estimated_cost_paise, description, reversal_of_id, created_at"
)
_ADDED_COLUMNS = (
    ("customers", "last_reminded_at", "TEXT"),
    ("shops", "voice_gender",
     "TEXT NOT NULL DEFAULT 'female' CHECK (voice_gender IN ('female', 'male'))"),
    ("shops", "preferred_language",
     "TEXT NOT NULL DEFAULT 'auto' CHECK (preferred_language IN ('auto', 'en-IN', 'hi-IN', 'ta-IN'))"),
    ("daily_summaries", "cash_sales_paise", "INTEGER NOT NULL DEFAULT 0"),
    ("items", "stock_milli", "INTEGER CHECK (stock_milli IS NULL OR stock_milli >= 0)"),
    ("items", "low_stock_threshold_milli", "INTEGER DEFAULT 5000"),
    ("items", "stock_epoch", "INTEGER NOT NULL DEFAULT 0"),
    ("ledger_entries", "stock_deducted_milli", "INTEGER"),
    ("ledger_entries", "stock_epoch", "INTEGER"),
    ("shops", "voice_defaults_applied", "TEXT"),  # last DEFAULT_VOICE_* pair applied, e.g. "en-IN/male"
)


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
    for table, column, definition in _ADDED_COLUMNS:  # fixed identifiers, no user input
        if column not in {row["name"] for row in connection.execute(f"PRAGMA table_info({table})")}:
            connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def _rebuild_ledger_for_cash_sales(connection: sqlite3.Connection) -> None:
    """SQLite cannot alter NOT NULL / CHECK, so copy the ledger into the new table shape.

    Follows SQLite's documented rebuild procedure; every row and id is preserved.
    """
    def needs_rebuild() -> bool:
        row = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'ledger_entries'").fetchone()
        return "'cash_sale'" not in row["sql"]

    if not needs_rebuild():
        return
    connection.execute("PRAGMA foreign_keys=OFF;")  # only settable outside a transaction
    try:
        with write_tx(connection):
            if needs_rebuild():
                connection.execute(LEDGER_TABLE.format(name="ledger_entries_new"))
                connection.execute(
                    f"INSERT INTO ledger_entries_new ({_LEDGER_COLUMNS}) "
                    f"SELECT {_LEDGER_COLUMNS} FROM ledger_entries")
                connection.execute("DROP TABLE ledger_entries")
                connection.execute("ALTER TABLE ledger_entries_new RENAME TO ledger_entries")
                if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
                    raise sqlite3.IntegrityError("ledger migration would break foreign keys")
    finally:
        connection.execute("PRAGMA foreign_keys=ON;")


def _apply_voice_defaults(connection: sqlite3.Connection) -> None:
    """Set the configured default Voice Language and voice once per configured value.

    New shops and existing ones (e.g. a Docker volume from an earlier build) get it on the next
    start; after that a choice made in Settings is never overwritten, until the configured
    default itself changes. Nothing configured: nothing happens.
    """
    language, gender = config.DEFAULT_VOICE_LANGUAGE, config.DEFAULT_VOICE_GENDER
    if (language, gender) == ("auto", "female"):
        return
    wanted = f"{language}/{gender}"
    connection.execute(
        "UPDATE shops SET preferred_language = ?, voice_gender = ?, voice_defaults_applied = ? "
        "WHERE voice_defaults_applied IS NOT ?", (language, gender, wanted, wanted))


def initialize_db() -> None:
    from app import seed  # local import avoids a cycle

    with connect() as connection:
        connection.executescript(SCHEMA)
        connection.execute(LEDGER_TABLE.format(name="ledger_entries"))
        _rebuild_ledger_for_cash_sales(connection)
        for statement in LEDGER_INDEXES:
            connection.execute(statement)
        with write_tx(connection):
            _migrate(connection)
            if connection.execute("SELECT 1 FROM shops LIMIT 1").fetchone() is None:
                seed.seed_demo_shop(connection)
            _apply_voice_defaults(connection)
