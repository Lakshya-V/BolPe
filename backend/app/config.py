import os
import secrets


def _as_bool(value: str | None, default: bool) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


MOCK_MODE = _as_bool(os.getenv("MOCK_MODE"), True)
SARVAM_API_KEY = os.getenv("SARVAM_API_KEY", "").strip()
DB_PATH = os.getenv("DB_PATH", "./data/bolpe.db")
_configured_secret = os.getenv("APP_SECRET", "").strip()
TOKEN_SECRET = _configured_secret.encode("utf-8") if _configured_secret else secrets.token_bytes(32)
TOKEN_TTL_SECONDS = 12 * 60 * 60
