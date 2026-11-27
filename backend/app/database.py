import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from app import config

DB_PATH = config.DB_PATH


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    path = Path(DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA journal_mode = WAL")
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def initialize_db() -> None:
    with connect() as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS accounts (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                name TEXT NOT NULL,
                pin_salt BLOB NOT NULL,
                pin_hash BLOB NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS ledger_entries (
                id TEXT PRIMARY KEY,
                account_id INTEGER NOT NULL REFERENCES accounts(id),
                direction TEXT NOT NULL CHECK (direction IN ('in', 'out')),
                amount_paise INTEGER NOT NULL CHECK (amount_paise > 0),
                description TEXT NOT NULL,
                created_at TEXT NOT NULL,
                reverses_id TEXT UNIQUE REFERENCES ledger_entries(id)
            );
            CREATE INDEX IF NOT EXISTS ledger_account_created
                ON ledger_entries(account_id, created_at DESC);
            """
        )
