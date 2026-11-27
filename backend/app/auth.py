"""Shop PIN: bcrypt hashing, 5-attempt / 60 s lockout, server-side X-Shop-Pin checks."""

import re
from datetime import timedelta

import bcrypt
from fastapi import Depends, Header, HTTPException, status

from app import database, limits, timeutil

_PIN_RE = re.compile(r"^\d{4}$")


def current_shop_id() -> int:
    """Single-shop deployment. Every query still filters by this shop_id."""
    return limits.DEFAULT_SHOP_ID


def hash_pin(pin: str) -> str:
    if not _PIN_RE.fullmatch(pin):
        raise ValueError("PIN must be exactly 4 digits")
    return bcrypt.hashpw(pin.encode("ascii"), bcrypt.gensalt(rounds=limits.BCRYPT_ROUNDS)).decode("ascii")


def verify_pin_hash(pin: str, pin_hash: str) -> bool:
    if not _PIN_RE.fullmatch(pin):
        return False
    try:
        return bcrypt.checkpw(pin.encode("ascii"), pin_hash.encode("ascii"))
    except ValueError:
        return False


def require_shop_pin(
    x_shop_pin: str | None = Header(default=None, alias="X-Shop-Pin"),
    shop_id: int = Depends(current_shop_id),
) -> int:
    """FastAPI dependency for protected endpoints. Never logs or echoes the PIN."""
    if not x_shop_pin:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Shop PIN required")
    with database.connect() as connection:
        shop = connection.execute(
            "SELECT pin_hash, pin_locked_until FROM shops WHERE id = ?", (shop_id,)
        ).fetchone()
        if shop is None:
            raise HTTPException(status_code=404, detail="Shop not found")
        now = timeutil.now_utc()
        _raise_if_locked(shop["pin_locked_until"], now)

        ok = verify_pin_hash(x_shop_pin, shop["pin_hash"])
        with database.write_tx(connection):
            if ok:
                connection.execute(
                    "UPDATE shops SET failed_pin_attempts = 0, pin_locked_until = NULL WHERE id = ?", (shop_id,)
                )
                return shop_id
            connection.execute(
                "UPDATE shops SET failed_pin_attempts = failed_pin_attempts + 1 WHERE id = ?", (shop_id,)
            )
            attempts = connection.execute(
                "SELECT failed_pin_attempts FROM shops WHERE id = ?", (shop_id,)
            ).fetchone()[0]
            locked_until = None
            if attempts >= limits.PIN_MAX_ATTEMPTS:
                locked_until = timeutil.to_iso(now + timedelta(seconds=limits.PIN_LOCKOUT_SECONDS))
                connection.execute(
                    "UPDATE shops SET failed_pin_attempts = 0, pin_locked_until = ? WHERE id = ?",
                    (locked_until, shop_id),
                )
    if locked_until:
        _raise_if_locked(locked_until, now)
    remaining = limits.PIN_MAX_ATTEMPTS - attempts
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=f"Galat PIN. {remaining} koshish baaki.",
    )


def _raise_if_locked(locked_until: str | None, now) -> None:
    if not locked_until:
        return
    until = timeutil.parse_iso(locked_until)
    if until > now:
        wait = max(1, int((until - now).total_seconds() + 0.999))
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Bahut galat koshish. {wait} second baad try karein.",
            headers={"Retry-After": str(wait)},
        )
