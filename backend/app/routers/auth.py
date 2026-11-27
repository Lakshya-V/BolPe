import sqlite3
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException

from app import database
from app.auth import create_token, hash_pin, verify_pin
from app.schemas import LoginRequest, SetupRequest

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.get("/status")
def auth_status() -> dict[str, bool]:
    with database.connect() as connection:
        configured = connection.execute("SELECT 1 FROM accounts WHERE id = 1").fetchone() is not None
    return {"configured": configured}


@router.post("/setup")
def setup_account(body: SetupRequest) -> dict[str, str]:
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Name cannot be blank")
    salt, pin_hash = hash_pin(body.pin)
    try:
        with database.connect() as connection:
            connection.execute(
                "INSERT INTO accounts (id, name, pin_salt, pin_hash, created_at) VALUES (1, ?, ?, ?, ?)",
                (name, salt, pin_hash, datetime.now(timezone.utc).isoformat(timespec="seconds")),
            )
    except sqlite3.IntegrityError as error:
        raise HTTPException(status_code=409, detail="Account is already set up") from error
    return {"access_token": create_token(1), "token_type": "bearer", "name": name}


@router.post("/login")
def login(body: LoginRequest) -> dict[str, str]:
    with database.connect() as connection:
        account = connection.execute(
            "SELECT id, name, pin_salt, pin_hash FROM accounts WHERE id = 1"
        ).fetchone()
    if account is None or not verify_pin(body.pin, account["pin_salt"], account["pin_hash"]):
        raise HTTPException(status_code=401, detail="Incorrect PIN")
    return {
        "access_token": create_token(account["id"]),
        "token_type": "bearer",
        "name": account["name"],
    }
