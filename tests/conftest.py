import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Fail loudly if anything tries a real HTTP call (TestClient uses its own transport)."""
    import httpx

    def blocked(*_args, **_kwargs):
        raise AssertionError("External network call attempted during tests")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", blocked)

    # edge-tts talks over aiohttp, which the httpx guard cannot see.
    import aiohttp

    monkeypatch.setattr(aiohttp.ClientSession, "_ws_connect", blocked)
    monkeypatch.setattr(aiohttp.ClientSession, "_request", blocked)


@pytest.fixture(autouse=True)
def offline_neural_voice(monkeypatch):
    """By default the demo neural voice behaves as if there is no internet. Tests may override."""
    from app import neural_tts

    async def offline(_text, _voice):
        raise OSError("offline in tests")

    monkeypatch.setattr(neural_tts, "_fetch_mp3", offline)
    from app import reply_audio

    neural_tts.reset_cooldown()
    reply_audio.clear()  # each test starts with no cached speech
    yield
    neural_tts.reset_cooldown()
    reply_audio.clear()


@pytest.fixture
def client(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app import config, limits

    monkeypatch.setattr(config, "DATABASE_PATH", str(tmp_path / "test.db"))
    monkeypatch.setattr(config, "MOCK_MODE", True)
    monkeypatch.setattr(config, "SARVAM_API_KEY", "")
    monkeypatch.setattr(config, "OPENAI_API_KEY", "")
    monkeypatch.setattr(config, "NEURAL_TTS_ENABLED", True)
    monkeypatch.setattr(config, "LIVE_API_DAILY_LIMIT", 150)
    # Built-in defaults, whatever a developer's .env or a deployment sets.
    monkeypatch.setattr(config, "DEFAULT_VOICE_LANGUAGE", "auto")
    monkeypatch.setattr(config, "DEFAULT_VOICE_GENDER", "female")
    monkeypatch.setattr(config, "DEFAULT_UI_LANGUAGE", "hinglish")
    monkeypatch.setattr(limits, "BCRYPT_ROUNDS", 4)  # fast hashing in tests only

    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def db():
    """Open a connection to the current test database (use after `client`)."""
    from app import database

    def _open():
        return database.connect()

    return _open
