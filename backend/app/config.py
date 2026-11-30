import os

from dotenv import load_dotenv

load_dotenv()


def _as_bool(value: str | None, default: bool) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _choice(value: str | None, allowed: set[str], default: str) -> str:
    """One of `allowed`; blank or unknown values keep the built-in default."""
    value = (value or "").strip()
    return value if value in allowed else default


def _as_limit(value: str | None, default: int) -> int:
    """A whole number >= 0. Blank, negative or garbled values keep the safe default."""
    try:
        number = int((value or "").strip())
    except ValueError:
        return default
    return number if number >= 0 else default


MOCK_MODE = _as_bool(os.getenv("MOCK_MODE"), True)
SARVAM_API_KEY = os.getenv("SARVAM_API_KEY", "").strip()
SARVAM_STT_MODEL = os.getenv("SARVAM_STT_MODEL", "saaras:v3").strip()
SARVAM_TTS_MODEL = os.getenv("SARVAM_TTS_MODEL", "bulbul:v3").strip()
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "sarvam").strip()
LLM_MODEL = os.getenv("LLM_MODEL", "sarvam-105b").strip()
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
DATABASE_PATH = os.getenv("DATABASE_PATH", "").strip() or "./data/bolpe.db"
# Demo-mode neural voices send spoken text to Microsoft (see app/neural_tts.py). Any value other
# than a clear "yes" turns them off, so a typo can never send data out by accident.
NEURAL_TTS_ENABLED = _as_bool(os.getenv("NEURAL_TTS_ENABLED"), True)
# Paid Sarvam / OpenAI requests allowed per IST day (see app/api_usage.py). 0 = unlimited.
LIVE_API_DAILY_LIMIT = _as_limit(os.getenv("LIVE_API_DAILY_LIMIT"), 150)
# Deployment defaults (docker-compose.yml / render.yaml set English, male, English). Voice defaults
# are applied to the shop once per configured value (see database._apply_voice_defaults), so a
# choice made later in Settings is kept across restarts. Unset = built-in Auto / female / Hinglish.
DEFAULT_VOICE_LANGUAGE = _choice(os.getenv("DEFAULT_VOICE_LANGUAGE"), {"auto", "en-IN", "hi-IN", "ta-IN"}, "auto")
DEFAULT_VOICE_GENDER = _choice(os.getenv("DEFAULT_VOICE_GENDER"), {"female", "male"}, "female")
DEFAULT_UI_LANGUAGE = _choice(os.getenv("DEFAULT_UI_LANGUAGE"), {"hinglish", "en", "hi", "ta"}, "hinglish")
