"""Daily cap on paid upstream AI calls (Sarvam / OpenAI), counted per IST day in SQLite.

Every attempt counts, including ones that time out or fail, because the provider may still
bill them. The count lives in the database, so a restart does not reset it. When the cap is
reached callers get False and use the built-in fallbacks instead.
`LIVE_API_DAILY_LIMIT=0` means unlimited.
"""

import logging
import sqlite3

from app import config, database, limits, timeutil
from app import metrics as metrics_module

log = logging.getLogger("bolpe.voice")


def _today() -> str:
    return timeutil.ist_day(timeutil.now_utc())


def reserve() -> bool:
    """Take one call from today's allowance. Must be called before every upstream request."""
    limit = config.LIVE_API_DAILY_LIMIT
    day, shop_id = _today(), limits.DEFAULT_SHOP_ID
    warn = False
    try:
        with database.connect() as conn, database.write_tx(conn):  # atomic: concurrent calls can't overshoot
            conn.execute("INSERT OR IGNORE INTO api_usage (shop_id, day) VALUES (?, ?)", (shop_id, day))
            row = conn.execute(
                "SELECT calls, limit_warned FROM api_usage WHERE shop_id = ? AND day = ?", (shop_id, day)).fetchone()
            calls = row["calls"]
            allowed = limit == 0 or calls < limit
            if allowed:
                calls += 1
                conn.execute("UPDATE api_usage SET calls = ? WHERE shop_id = ? AND day = ?", (calls, shop_id, day))
            if limit and calls >= limit and not row["limit_warned"]:
                warn = True  # once per day, remembered across restarts
                conn.execute("UPDATE api_usage SET limit_warned = 1 WHERE shop_id = ? AND day = ?", (shop_id, day))
    except sqlite3.Error as error:
        # If a capped call cannot be counted, don't make it.
        log.warning("could not record upstream API usage: %s", type(error).__name__)
        return limit == 0
    if warn:
        log.warning("LIVE_API_DAILY_LIMIT (%d) reached for %s (IST); using built-in fallbacks until tomorrow",
                    limit, day)
    if not allowed:
        metrics_module.incr("upstream_blocked_by_daily_limit")
    return allowed


def calls_today() -> int:
    with database.connect() as conn:
        row = conn.execute("SELECT calls FROM api_usage WHERE shop_id = ? AND day = ?",
                           (limits.DEFAULT_SHOP_ID, _today())).fetchone()
    return row["calls"] if row else 0


def limit_reached() -> bool:
    """Read-only check used to tell the app to stop relying on live voice."""
    limit = config.LIVE_API_DAILY_LIMIT
    if not limit:
        return False
    try:
        return calls_today() >= limit
    except sqlite3.Error:
        return False  # health checks must not fail; reserve() still blocks uncounted calls
