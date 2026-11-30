"""Fixed product limits. Env-driven settings live in app.config."""

DEFAULT_SHOP_ID = 1

# Voice (see .claude/skills/sarvam-voice/SKILL.md)
UPSTREAM_TIMEOUT_SECONDS = 7.0  # per speech-to-text or LLM call; live networks are often slower than 2.5 s
# Sarvam speech; on timeout or error the edge-tts voice (NEURAL_TTS_TIMEOUT_SECONDS) answers instead,
# so a reply waits at most 4 + 6 s. voice.js waits a little longer than both together.
TTS_TIMEOUT_SECONDS = 4.0
# Spoken replies a little faster than normal speech (Sarvam `pace`, edge-tts `rate`): the
# "Confirm karein?" prompt ends ~0.5 s sooner, so the mic opens sooner. Still natural.
TTS_PACE = 1.1
NEURAL_TTS_RATE = "+10%"
MAX_RECORDING_SECONDS = 15
MAX_AUDIO_BYTES = 2 * 1024 * 1024
RETRY_CONFIDENCE = 0.65
DEMO_BADGE = "Demo Voice Mode (No API Key Required)"
NEURAL_TTS_TIMEOUT_SECONDS = 6.0  # edge-tts voices: demo mode, and live mode when Sarvam speech fails
NEURAL_TTS_COOLDOWN_SECONDS = 3  # after repeated failures, use the browser voice at once for this long
# `/process` with speak=true waits this long for the reply's audio, then answers without it
# (the app asks /speak, which joins the same synthesis). Keeps the pop-up from waiting on slow audio.
INLINE_TTS_WAIT_SECONDS = 2.5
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
