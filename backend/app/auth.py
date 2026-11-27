import base64
import hashlib
import hmac
import secrets
import sqlite3
import time

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app import config, database

bearer = HTTPBearer(auto_error=False)
_PBKDF2_ROUNDS = 600_000


def hash_pin(pin: str, salt: bytes | None = None) -> tuple[bytes, bytes]:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), salt, _PBKDF2_ROUNDS)
    return salt, digest


def verify_pin(pin: str, salt: bytes, expected_hash: bytes) -> bool:
    _, candidate = hash_pin(pin, salt)
    return hmac.compare_digest(candidate, expected_hash)


def _b64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _sign(payload: str) -> str:
    signature = hmac.new(config.TOKEN_SECRET, payload.encode("ascii"), hashlib.sha256).digest()
    return _b64(signature)


def create_token(account_id: int) -> str:
    payload = f"{account_id}.{int(time.time()) + config.TOKEN_TTL_SECONDS}"
    return f"{_b64(payload.encode('ascii'))}.{_sign(payload)}"


def _decode_token(token: str) -> int | None:
    try:
        encoded_payload, signature = token.split(".", 1)
        padded = encoded_payload + "=" * (-len(encoded_payload) % 4)
        payload = base64.urlsafe_b64decode(padded.encode("ascii")).decode("ascii")
        account_id_text, expires_text = payload.split(".", 1)
        if not hmac.compare_digest(_sign(payload), signature):
            return None
        if int(expires_text) <= int(time.time()):
            return None
        return int(account_id_text)
    except (ValueError, UnicodeError):
        return None


def require_account(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
) -> sqlite3.Row:
    if credentials is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="PIN required")
    account_id = _decode_token(credentials.credentials)
    if account_id is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session expired; sign in again")
    with database.connect() as connection:
        account = connection.execute("SELECT id, name FROM accounts WHERE id = ?", (account_id,)).fetchone()
    if account is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account not found")
    return account
