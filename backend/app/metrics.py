"""In-process operational counters for /api/metrics. No PII, transcripts, or PINs."""

import threading
from collections import Counter

_lock = threading.Lock()
_counters: Counter[str] = Counter()
_latency_ms_total = 0.0
_latency_samples = 0


def incr(name: str, amount: int = 1) -> None:
    with _lock:
        _counters[name] += amount


def observe_latency(milliseconds: float) -> None:
    global _latency_ms_total, _latency_samples
    with _lock:
        _latency_ms_total += milliseconds
        _latency_samples += 1


def snapshot() -> dict:
    with _lock:
        average = round(_latency_ms_total / _latency_samples, 1) if _latency_samples else None
        return {"counters": dict(sorted(_counters.items())), "voice_avg_latency_ms": average}
