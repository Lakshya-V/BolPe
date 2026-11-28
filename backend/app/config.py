import os

from dotenv import load_dotenv

load_dotenv()


def _as_bool(value: str | None, default: bool) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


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
