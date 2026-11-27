from fastapi.testclient import TestClient

from app import config, database
from app.main import app
from app.voice_pipeline import parse_transaction


def test_voice_parser_handles_hinglish_and_corrected_amount():
    result = parse_transaction("Ramesh ko 500 nahi, 600 rupaye diye")

    assert result["direction"] == "out"
    assert result["amount_paise"] == 60_000
    assert result["needs_clarification"] is False


def test_voice_parser_requests_clarification_when_ambiguous():
    result = parse_transaction("Ramesh ke 600 rupaye")

    assert result["amount_paise"] == 60_000
    assert result["direction"] is None
    assert result["needs_clarification"] is True


def test_setup_ledger_undo_and_zero_key_boot(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setattr(config, "MOCK_MODE", True)
    monkeypatch.setattr(config, "SARVAM_API_KEY", "")

    with TestClient(app) as client:
        assert client.get("/api/health").json() == {"status": "ok"}
        assert client.get("/api/auth/status").json() == {"configured": False}
        setup = client.post("/api/auth/setup", json={"name": "Asha", "pin": "1234"})
        assert setup.status_code == 200
        headers = {"Authorization": f"Bearer {setup.json()['access_token']}"}

        proposed = client.post(
            "/api/voice/interpret",
            headers=headers,
            json={"transcript": "Ramesh se 250 rupaye mile"},
        )
        assert proposed.status_code == 200
        assert proposed.json()["amount_paise"] == 25_000
        assert client.get("/api/ledger", headers=headers).json() == []

        saved = client.post(
            "/api/ledger",
            headers=headers,
            json={
                "direction": proposed.json()["direction"],
                "amount_paise": proposed.json()["amount_paise"],
                "description": proposed.json()["description"],
            },
        )
        entry_id = saved.json()["id"]
        assert client.get("/api/analytics/summary", headers=headers).json()["balance_paise"] == 25_000

        reversal = client.post(f"/api/ledger/{entry_id}/undo", headers=headers)
        assert reversal.status_code == 200
        assert reversal.json()["direction"] == "out"
        assert reversal.json()["reverses_id"] == entry_id
        assert client.post(f"/api/ledger/{entry_id}/undo", headers=headers).status_code == 409
        assert client.get("/api/analytics/summary", headers=headers).json()["balance_paise"] == 0

        assert client.get("/api/voice/capabilities").json() == {
            "browser_voice": True,
            "sarvam_voice": False,
        }
