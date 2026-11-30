"""Indian neural voices for demo mode, via the `edge-tts` package (no API key).

PRIVACY: this sends the text being spoken (which can include customer names and amounts) to
Microsoft's online text-to-speech service, and needs internet access. `edge-tts` uses the
service behind Microsoft Edge's "Read aloud"; it is not a contracted API and may change.
Only speech output uses it; understanding commands and all money maths stay local.

Set NEURAL_TTS_ENABLED=false to send nothing to Microsoft; the browser's voice is used instead.
Any failure also returns None for the same fallback. Text is never logged.
"""

import asyncio
import base64
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout

from app import config, limits
from app import metrics as metrics_module

log = logging.getLogger("bolpe.voice")

VOICES = {
    ("en-IN", "female"): "en-IN-NeerjaNeural",
    ("en-IN", "male"): "en-IN-PrabhatNeural",
    ("hi-IN", "female"): "hi-IN-SwaraNeural",
    ("hi-IN", "male"): "hi-IN-MadhurNeural",
    ("ta-IN", "female"): "ta-IN-PallaviNeural",
    ("ta-IN", "male"): "ta-IN-ValluvarNeural",
}

_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="bolpe-edge-tts")
_skip_until = 0.0  # during an outage, don't make every prompt wait for the timeout again
_failures_in_a_row = 0


def reset_cooldown() -> None:
    global _skip_until, _failures_in_a_row
    _skip_until = 0.0
    _failures_in_a_row = 0


async def _fetch_mp3(text: str, voice: str) -> bytes:
    import edge_tts  # imported lazily so a broken install can never stop the app booting

    audio = bytearray()
    async for chunk in edge_tts.Communicate(text, voice, rate=limits.NEURAL_TTS_RATE).stream():
        if chunk["type"] == "audio":
            audio.extend(chunk["data"])
    return bytes(audio)


def _run(text: str, voice: str) -> bytes:
    return asyncio.run(asyncio.wait_for(_fetch_mp3(text, voice), limits.NEURAL_TTS_TIMEOUT_SECONDS))


def synthesize(text: str, language: str, voice_gender: str) -> str | None:
    """Base64 MP3, or None if the neural voice is unavailable right now."""
    global _skip_until, _failures_in_a_row
    if not config.NEURAL_TTS_ENABLED:  # privacy switch: the text goes nowhere
        return None
    if time.monotonic() < _skip_until:
        return None
    voice = VOICES[(language, voice_gender)]
    metrics_module.incr("neural_tts_calls")
    future = _executor.submit(_run, text, voice)
    try:
        # A hard wall-clock cap: DNS lookups can outlive the asyncio timeout when offline.
        audio = future.result(timeout=limits.NEURAL_TTS_TIMEOUT_SECONDS)
        if audio:
            _failures_in_a_row = 0
            return base64.b64encode(audio).decode("ascii")
        log.warning("neural voice returned no audio")
    except (FutureTimeout, TimeoutError):
        log.warning("neural voice timed out")
    except Exception as error:  # any library, network or service failure means "use the browser"
        log.warning("neural voice failed: %s", type(error).__name__)
    metrics_module.incr("neural_tts_failures")
    _failures_in_a_row += 1
    if _failures_in_a_row >= limits.NEURAL_TTS_FAILURES_BEFORE_COOLDOWN:
        _skip_until = time.monotonic() + limits.NEURAL_TTS_COOLDOWN_SECONDS
    return None
