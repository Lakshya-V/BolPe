"""Audio for spoken replies: one place that picks Sarvam or edge-tts, with a small memory cache.

* Live voice (key set, within today's allowance): Sarvam bulbul first; on an error or timeout the
  edge-tts neural voice answers instead. Otherwise (demo mode, cap reached): edge-tts.
  `NEURAL_TTS_ENABLED=false` still means nothing goes to Microsoft.
* Successful audio is kept in an LRU cache of 128 clips keyed by (mode, language, gender, text),
  so repeated prompts ("Likh diya", "Haan ya nahi boliye") cost no upstream call and no daily-cap
  request. The cache is process memory only: never written to disk or logged, lost on restart,
  and cleared by Fresh Shop Reset and customer deletion because replies can contain names.
* Identical requests already in progress share one upstream call, so `/process` handing back
  early (see `get(wait=...)`) and the app then asking `/speak` for the same sentence costs one call.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout

from app import limits, metrics, neural_tts, voice_pipeline

MAX_ENTRIES = 128
MAX_CLIP_CHARS = 1_500_000  # base64; very long replies are unique anyway, don't hold megabytes for them

Audio = tuple[str, str]  # (base64 audio, content type)

_cache: OrderedDict[tuple, Audio] = OrderedDict()
_inflight: dict[tuple, Future] = {}
_lock = threading.Lock()
_executor = ThreadPoolExecutor(max_workers=8, thread_name_prefix="bolpe-reply-audio")


def clear() -> None:
    with _lock:
        _cache.clear()


def _lookup(keys: list[tuple]) -> Audio | None:
    with _lock:
        for key in keys:
            if key in _cache:
                _cache.move_to_end(key)
                return _cache[key]
    return None


def _store(key: tuple, audio: Audio) -> None:
    if len(audio[0]) > MAX_CLIP_CHARS:
        return
    with _lock:
        _cache[key] = audio
        _cache.move_to_end(key)
        while len(_cache) > MAX_ENTRIES:
            _cache.popitem(last=False)


def _produce(job: tuple, text: str, language: str, gender: str) -> Audio | None:
    try:
        if voice_pipeline.live_voice_enabled():
            audio = voice_pipeline.synthesize(text, language, gender)
            if audio:
                mime = "audio/wav" if audio.startswith("UklGR") else "audio/mpeg"  # "RIFF" = WAV
                _store(("sarvam", language, gender, text), (audio, mime))
                return audio, mime
        audio = neural_tts.synthesize(text, language, gender)
        if audio:
            _store(("neural", language, gender, text), (audio, "audio/mpeg"))
            return audio, "audio/mpeg"
        return None
    finally:
        with _lock:
            _inflight.pop(job, None)


def get(text: str, language: str, gender: str, wait: float | None = None) -> Audio | None:
    """(base64, content type), or None: the app then uses the browser voice.

    `wait` caps how long to block. If it runs out the synthesis carries on in the background
    and fills the cache, so the next request for the same sentence is instant."""
    text = text.strip()
    if not text:
        return None
    live = voice_pipeline.live_voice_active()
    keys = [("sarvam", language, gender, text)] if live else []
    keys.append(("neural", language, gender, text))
    hit = _lookup(keys)
    if hit:
        metrics.incr("tts_cache_hits")
        return hit
    job = ("live" if live else "demo", language, gender, text)
    with _lock:
        future = _inflight.get(job)
        if future is None:
            future = _executor.submit(_produce, job, text, language, gender)
            _inflight[job] = future
    limit = wait if wait is not None else limits.TTS_TIMEOUT_SECONDS + limits.NEURAL_TTS_TIMEOUT_SECONDS + 1
    try:
        return future.result(timeout=limit)
    except FutureTimeout:
        metrics.incr("tts_inline_not_ready")
    except Exception:  # noqa: BLE001  any failure means "use the browser voice", never a 500
        metrics.incr("tts_errors")
    return None
