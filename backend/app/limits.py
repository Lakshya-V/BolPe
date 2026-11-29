"""Fixed product limits. Env-driven settings live in app.config."""

DEFAULT_SHOP_ID = 1

# Voice (see .claude/skills/sarvam-voice/SKILL.md)
UPSTREAM_TIMEOUT_SECONDS = 7.0  # per speech-to-text or LLM call; live networks are often slower than 2.5 s
TTS_TIMEOUT_SECONDS = 8.0  # bulbul:v3 needs longer for long replies; voice.js waits a little longer
MAX_RECORDING_SECONDS = 15
MAX_AUDIO_BYTES = 2 * 1024 * 1024
RETRY_CONFIDENCE = 0.65
DEMO_BADGE = "Demo Voice Mode (No API Key Required)"
NEURAL_TTS_TIMEOUT_SECONDS = 3.0  # edge-tts demo voices
NEURAL_TTS_COOLDOWN_SECONDS = 30  # after repeated failures, use the browser voice at once for this long
# One slow long sentence must not switch the next prompts to the browser voice.
NEURAL_TTS_FAILURES_BEFORE_COOLDOWN = 2

# Ledger
UNDO_WINDOW_SECONDS = 10
PENDING_TTL_SECONDS = 30 * 60
MAX_AMOUNT_PAISE = 1_000_000_000  # ₹1 crore per line
MAX_QUANTITY_MILLI = 1_000_000  # 1,000 units per line

# Stock (opt-in per item)
MAX_STOCK_MILLI = 100_000_000  # 100,000 units
LOW_STOCK_THRESHOLD_MILLI = 5_000  # default: 5 units

# Shop PIN (see SECURITY.md)
PIN_MAX_ATTEMPTS = 5
PIN_LOCKOUT_SECONDS = 60
BCRYPT_ROUNDS = 12
