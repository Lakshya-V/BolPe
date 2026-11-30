"""Phase 1 golden tests. Every test boots a fresh seeded SQLite DB in MOCK_MODE with no keys."""

import sqlite3
from datetime import timedelta

import pytest

from app import ledger_store, timeutil, voice_pipeline

PIN = {"X-Shop-Pin": "1234"}
WRONG_PIN = {"X-Shop-Pin": "0000"}


# ---------------------------------------------------------------- helpers

def customer_by_name(client, name):
    return next(c for c in client.get("/api/customers").json() if c["name"] == name)


def process(client, text, confidence=1.0):
    response = client.post("/api/voice/process", json={"text": text, "confidence": confidence})
    assert response.status_code == 200, response.text
    return response.json()


def assert_ledger_consistent(db):
    with db() as conn:
        assert ledger_store.balance_mismatches(conn, 1) == []


def catalogs(db):
    from app import ledger_service

    with db() as conn:
        return ledger_service.load_catalog(conn, 1)


def shift_clock(monkeypatch, seconds):
    real_now = timeutil.now_utc()
    monkeypatch.setattr(timeutil, "now_utc", lambda: real_now + timedelta(seconds=seconds))


# ---------------------------------------------------------------- boot & seed

def test_zero_key_boot_runs_demo_without_network(client):
    assert client.get("/api/health").json() == {"status": "ok", "voice_mode": "demo", "mock_mode": True}
    caps = client.get("/api/voice/capabilities").json()
    assert caps["voice_mode"] == "demo"
    assert caps["demo_badge"] == "Demo Voice Mode (No API Key Required)"
    assert caps["max_recording_seconds"] == 15

    settings = client.get("/api/settings").json()
    assert settings["shop_name"] == "Lakshmi Kirana & General Store"
    assert settings["pin_display"] == "••••"

    # Full voice -> confirm -> commit loop with blank keys (no_network fixture blocks real HTTP).
    result = process(client, "Karthik ko 1 kilo atta likh do")
    assert result["status"] == "ready"
    committed = client.post("/api/ledger/commit", json={"idempotency_key": result["idempotency_key"]})
    assert committed.status_code == 200
    assert client.post("/api/voice/speak", json={"text": "Theek hai"}).json()["fallback"] == "browser"


def test_seed_balances_equal_ledger_sum_with_aging_buckets(client, db):
    customers = client.get("/api/customers").json()
    assert len(customers) == 12
    assert len(client.get("/api/items").json()) == 6
    assert_ledger_consistent(db)

    gupta = customer_by_name(client, "Ramesh Gupta")
    yadav = customer_by_name(client, "Ramesh Yadav")
    assert (gupta["balance_paise"], gupta["house"]) == (131_500, "B-12")
    assert (yadav["balance_paise"], yadav["phone"]) == (60_000, None)

    with db() as conn:
        shop = conn.execute("SELECT upi_id, owner_name FROM shops WHERE id = 1").fetchone()
        cheeni = conn.execute("SELECT unit_price_paise FROM items WHERE shop_id = 1 AND name = 'Cheeni'").fetchone()
    assert (shop["upi_id"], shop["owner_name"]) == ("lakshmikirana@upi", "Suresh Kumar")
    assert cheeni["unit_price_paise"] == 4_500

    summary = client.get("/api/analytics/summary").json()
    aging = summary["aging"]
    assert all(aging[k] > 0 for k in ("0_7_days", "8_30_days", "30_plus_days"))
    assert sum(aging.values()) == summary["total_outstanding_paise"]
    assert summary["margin_on_sales"]["label"] == "Margin on Sales"
    assert client.get(f"/api/customers/{gupta['id']}").json()["aging"] == {
        "0_7_days": 40_000, "8_30_days": 61_500, "30_plus_days": 30_000,
    }


# ---------------------------------------------------------------- parser

def test_mid_sentence_correction_parser(client, db):
    customers, items = catalogs(db)
    cheeni = next(i["id"] for i in items if i["name"] == "Cheeni")
    parsed = voice_pipeline.parse_utterance("2 kilo cheeni, nahi, 5 kilo kar do, aur 300 kaat lo", customers, items)
    assert parsed.intent == "mixed_entry"
    assert parsed.lines == [
        {"entry_type": "credit_sale", "item_id": cheeni, "quantity_milli": 5_000, "amount_paise": None},
        {"entry_type": "payment_received", "item_id": None, "quantity_milli": None, "amount_paise": 30_000},
    ]


def test_mid_sentence_correction_commits_one_group(client, db):
    gupta = customer_by_name(client, "Ramesh Gupta")
    result = process(client, "Ramesh Gupta ko 2 kilo cheeni, nahi, 5 kilo kar do, aur 300 kaat lo")
    assert result["status"] == "ready"
    assert result["intent"] == "mixed_entry"
    assert result["customer"]["id"] == gupta["id"]
    assert result["totals"] == {"credit_sale_paise": 22_500, "payment_paise": 30_000}
    assert result["prompt"].endswith("Confirm karein?")

    committed = client.post("/api/ledger/commit", json={"idempotency_key": result["idempotency_key"]}).json()
    assert committed["balance_paise"] == 131_500 + 22_500 - 30_000
    assert [e["entry_type"] for e in committed["entries"]] == ["credit_sale", "payment_received"]
    assert len({e["group_id"] for e in client.get(f"/api/ledger?customer_id={gupta['id']}&limit=2").json()}) == 1
    assert_ledger_consistent(db)


@pytest.mark.parametrize("phrase,expected_milli", [
    ("aadha kilo", 500), ("paav kilo", 250), ("dedh kilo", 1_500), ("dhai kilo", 2_500),
    ("paanch sau gram", 500), ("2 kilo", 2_000),
])
def test_indian_unit_math(client, db, phrase, expected_milli):
    customers, items = catalogs(db)
    parsed = voice_pipeline.parse_utterance(f"Karthik ko {phrase} cheeni", customers, items)
    assert parsed.lines[0]["quantity_milli"] == expected_milli


def test_hindi_and_tamil_utterances(client, db):
    customers, items = catalogs(db)
    hindi = voice_pipeline.parse_utterance("रमेश गुप्ता ने ५०० रुपये जमा किए", customers, items)
    assert hindi.intent == "payment_received"
    assert hindi.lines[0]["amount_paise"] == 50_000
    assert len(hindi.customer_ids) == 1

    tamil = voice_pipeline.parse_utterance("கார்த்திக் இரண்டு கிலோ சர்க்கரை", customers, items)
    assert tamil.intent == "credit_sale"
    assert tamil.lines[0]["quantity_milli"] == 2_000
    karthik = next(c["id"] for c in customers if c["name"] == "Karthik Raman")
    assert tamil.customer_ids == [karthik]


def test_low_confidence_asks_retry(client):
    result = process(client, "r... ko ... kilo ...", confidence=0.41)
    assert result["status"] == "retry"
    assert result["prompt"] == "Awaaz saaf nahi aayi, dobara boliye"
    assert result["idempotency_key"] is None


# ---------------------------------------------------------------- edge statuses

def test_duplicate_ramesh_disambiguation(client):
    yadav = customer_by_name(client, "Ramesh Yadav")
    result = process(client, "Ramesh ko aadha kilo cheeni likh do")
    assert result["status"] == "disambiguate"
    assert result["prompt"] == "Ramesh Gupta (B-12) ya Ramesh Yadav (doodh)?"
    assert [o["label"] for o in result["options"]] == ["Ramesh Gupta (B-12)", "Ramesh Yadav (doodh)"]

    blocked = client.post("/api/ledger/commit", json={"idempotency_key": result["idempotency_key"]})
    assert blocked.status_code == 409

    resolved = client.post("/api/voice/resolve", json={
        "idempotency_key": result["idempotency_key"], "customer_id": yadav["id"]}).json()
    assert resolved["status"] == "ready"
    assert resolved["totals"]["credit_sale_paise"] == 2_250

    # House number alone picks the right Ramesh.
    assert process(client, "Ramesh B-12 wale ko 1 kilo atta")["customer"]["name"] == "Ramesh Gupta"


def test_new_customer_and_needs_amount(client, db):
    new = process(client, "Mahesh ko dedh kilo atta likh do")
    assert new["status"] == "new_customer"
    assert new["prompt"] == "Mahesh list mein nahi hai. Naya customer jodein?"
    ready = client.post("/api/voice/resolve", json={
        "idempotency_key": new["idempotency_key"], "create_customer": True, "customer_phone": "9000012345"}).json()
    assert ready["status"] == "ready"
    committed = client.post("/api/ledger/commit", json={"idempotency_key": new["idempotency_key"]}).json()
    assert committed["customer"]["name"] == "Mahesh"
    assert committed["customer"]["phone"] == "919000012345"
    assert committed["balance_paise"] == 6_000

    oil = process(client, "Priya Nair ko 1 litre sunflower oil")
    assert oil["status"] == "needs_amount"
    assert oil["prompt"] == "Sunflower Oil ka rate save nahi hai—kitne rupaye likhne hain?"
    priced = client.post("/api/voice/resolve", json={
        "idempotency_key": oil["idempotency_key"], "amounts": {"0": 22_000}}).json()
    assert priced["status"] == "ready"
    assert priced["totals"]["credit_sale_paise"] == 22_000
    assert_ledger_consistent(db)


def test_overpayment_requires_advance_confirmation(client, db):
    result = process(client, "Ramesh Yadav ne 800 rupaye diye")
    assert result["intent"] == "payment_received"
    assert result["status"] == "ready"
    assert result["advance_warning"] == "Advance balance ₹200 banega — Confirm karein?"
    assert result["requires_advance_ack"] is True

    key = result["idempotency_key"]
    refused = client.post("/api/ledger/commit", json={"idempotency_key": key})
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "advance_confirmation_required"

    committed = client.post("/api/ledger/commit", json={"idempotency_key": key, "acknowledge_advance": True})
    assert committed.status_code == 200
    assert committed.json()["balance_paise"] == -20_000
    assert_ledger_consistent(db)


# ---------------------------------------------------------------- idempotency & undo

def test_commit_is_idempotent(client, db):
    key = process(client, "Arjun Singh ko 2 kilo atta")["idempotency_key"]
    first = client.post("/api/ledger/commit", json={"idempotency_key": key}).json()
    second = client.post("/api/ledger/commit", json={"idempotency_key": key}).json()
    assert second["replayed"] is True
    assert second["group_id"] == first["group_id"]
    with db() as conn:
        count = conn.execute("SELECT COUNT(*) FROM ledger_entries WHERE shop_id = 1 AND group_id = ?",
                             (first["group_id"],)).fetchone()[0]
    assert count == 1
    assert customer_by_name(client, "Arjun Singh")["balance_paise"] == 100_000 + 8_000


def test_group_undo_reverses_every_row_atomically(client, db):
    gupta = customer_by_name(client, "Ramesh Gupta")
    key = process(client, "Ramesh Gupta ko 2 kilo cheeni, nahi, 5 kilo kar do, aur 300 kaat lo")["idempotency_key"]
    group_id = client.post("/api/ledger/commit", json={"idempotency_key": key}).json()["group_id"]

    # Voice "undo" finds the group inside the 10 s window.
    assert process(client, "undo karo")["undo_group_id"] == group_id

    undone = client.post(f"/api/ledger/undo/{group_id}")
    assert undone.status_code == 200
    assert undone.json()["balance_paise"] == gupta["balance_paise"]

    with db() as conn:
        originals = conn.execute("SELECT id FROM ledger_entries WHERE shop_id = 1 AND group_id = ?", (group_id,)).fetchall()
        reversals = conn.execute(
            "SELECT reversal_of_id, amount_paise FROM ledger_entries WHERE shop_id = 1 AND group_id = ?",
            (undone.json()["reversal_group_id"],)).fetchall()
    assert sorted(r["reversal_of_id"] for r in reversals) == sorted(o["id"] for o in originals)
    assert sum(r["amount_paise"] for r in reversals) == -(22_500 - 30_000)

    assert client.post(f"/api/ledger/undo/{group_id}").status_code == 409
    assert client.post(f"/api/ledger/undo/{undone.json()['reversal_group_id']}").status_code == 409
    assert_ledger_consistent(db)


def test_undo_window_expires_after_10_seconds(client, monkeypatch):
    key = process(client, "Sunita Sharma ko 1 kilo cheeni")["idempotency_key"]
    group_id = client.post("/api/ledger/commit", json={"idempotency_key": key}).json()["group_id"]
    shift_clock(monkeypatch, 11)
    response = client.post(f"/api/ledger/undo/{group_id}")
    assert response.status_code == 409
    assert "nikal gaya" in response.json()["detail"]


# ---------------------------------------------------------------- PIN security

PROTECTED = [
    ("get", "/api/metrics", None),
    ("get", "/api/export/csv", None),
    ("put", "/api/settings/upi", {"upi_id": "newshop@upi"}),
    ("post", "/api/settings/verify-pin", None),
]


def test_pin_is_bcrypt_hashed(client, db):
    with db() as conn:
        pin_hash = conn.execute("SELECT pin_hash FROM shops WHERE id = 1").fetchone()[0]
    assert pin_hash.startswith("$2b$")
    assert "1234" not in pin_hash


@pytest.mark.parametrize("method,path,body", PROTECTED)
def test_protected_endpoints_verify_pin_server_side(client, method, path, body):
    call = getattr(client, method)
    kwargs = {"json": body} if body else {}
    assert call(path, **kwargs).status_code == 401
    assert call(path, headers=WRONG_PIN, **kwargs).status_code == 401
    assert call(path, headers=PIN, **kwargs).status_code == 200


def test_csv_export_contents(client):
    response = client.get("/api/export/csv", headers=PIN)
    assert response.headers["content-type"].startswith("text/csv")
    lines = response.text.strip().splitlines()
    assert lines[0].startswith("entry_id,created_at,group_id")
    assert len(lines) > 30


def test_pin_change_and_lockout(client, monkeypatch):
    assert client.put("/api/settings/pin", json={"new_pin": "5678"}).status_code == 401
    assert client.put("/api/settings/pin", json={"new_pin": "5678"}, headers=PIN).status_code == 200
    assert client.get("/api/metrics", headers=PIN).status_code == 401
    new_pin = {"X-Shop-Pin": "5678"}
    assert client.get("/api/metrics", headers=new_pin).status_code == 200

    statuses = [client.get("/api/metrics", headers=WRONG_PIN).status_code for _ in range(5)]
    assert statuses == [401, 401, 401, 401, 429]
    locked = client.get("/api/metrics", headers=new_pin)
    assert locked.status_code == 429  # even the right PIN is refused during cooldown
    assert int(locked.headers["Retry-After"]) <= 60

    shift_clock(monkeypatch, 61)
    assert client.get("/api/metrics", headers=new_pin).status_code == 200


def test_soft_delete_anonymizes_and_keeps_history(client, db):
    gupta = customer_by_name(client, "Ramesh Gupta")
    assert client.delete(f"/api/customers/{gupta['id']}").status_code == 401
    refused = client.delete(f"/api/customers/{gupta['id']}", headers=PIN)
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "balance_not_zero"

    deleted = client.delete(f"/api/customers/{gupta['id']}?confirm=true", headers=PIN).json()
    assert deleted["anonymized"] is True and "₹1,315" in deleted["warning"]

    with db() as conn:
        row = conn.execute("SELECT name, phone, is_deleted, balance_paise FROM customers WHERE id = ?",
                           (gupta["id"],)).fetchone()
        history = conn.execute("SELECT COUNT(*) FROM ledger_entries WHERE customer_id = ?", (gupta["id"],)).fetchone()[0]
    assert (row["name"], row["phone"], row["is_deleted"]) == ("Deleted Customer", None, 1)
    assert row["balance_paise"] == 131_500 and history > 0
    assert all(c["id"] != gupta["id"] for c in client.get("/api/customers").json())
    assert_ledger_consistent(db)

    # Zero-balance customers delete without the confirm step.
    iyer = customer_by_name(client, "Lakshmi Iyer")
    assert client.delete(f"/api/customers/{iyer['id']}", headers=PIN).json()["warning"] is None


# ---------------------------------------------------------------- reminders & queries

def test_whatsapp_reminder_link_and_queries(client):
    gupta = customer_by_name(client, "Ramesh Gupta")
    yadav = customer_by_name(client, "Ramesh Yadav")
    reminder = client.get(f"/api/customers/{gupta['id']}/reminder").json()
    assert reminder["wa_link"].startswith("https://wa.me/919000000001?text=")
    assert "%E2%82%B91%2C315" in reminder["wa_link"]  # ₹1,315 URL-encoded
    assert client.get(f"/api/customers/{yadav['id']}/reminder").status_code == 409  # no phone

    balance = process(client, "Ramesh Gupta ka kitna baaki hai")
    assert balance["intent"] == "balance_query"
    assert balance["answer"] == "Ramesh Gupta ka ₹1,315 baaki hai."
    assert process(client, "aaj ki bikri kitni hui")["intent"] == "summary_query"
    assert process(client, "haan theek hai")["intent"] == "confirm"
    assert process(client, "nahi rehne do")["intent"] == "cancel"


def test_doorstep_filter(client):
    names = {c["name"] for c in client.get("/api/customers?doorstep=true").json()}
    assert names == {"Ramesh Gupta", "Ramesh Yadav", "Fatima Begum", "Geeta Devi"}


# ---------------------------------------------------------------- Phase 2 backend support

def test_reminder_mark_sent_sets_timestamp(client):
    gupta = customer_by_name(client, "Ramesh Gupta")
    assert gupta["last_reminded_at"] is None
    marked = client.post(f"/api/customers/{gupta['id']}/reminder/sent")
    assert marked.status_code == 200
    assert marked.json()["last_reminded_at"] is not None
    assert customer_by_name(client, "Ramesh Gupta")["last_reminded_at"] == marked.json()["last_reminded_at"]


@pytest.mark.parametrize("query,expected", [
    ("ramesh", {"Ramesh Gupta", "Ramesh Yadav"}),
    ("रमेश", {"Ramesh Gupta", "Ramesh Yadav"}),
    ("ரமேஷ்", {"Ramesh Gupta", "Ramesh Yadav"}),
    ("b12", {"Ramesh Gupta"}),
    ("B-12", {"Ramesh Gupta"}),
    ("doodh", {"Ramesh Yadav"}),
])
def test_customer_search_handles_scripts_and_house_numbers(client, query, expected):
    found = {c["name"] for c in client.get("/api/customers", params={"q": query}).json()}
    assert found == expected


def test_top_overdue_customers_excludes_recent_only_dues(client):
    top = client.get("/api/analytics/summary").json()["top_overdue_customers"]
    assert 0 < len(top) <= 5
    names = [c["name"] for c in top]
    assert "Karthik Raman" not in names  # only a 2-day-old sale
    assert all(c["overdue_paise"] > 0 for c in top)
    assert top[0]["overdue_30_plus_paise"] >= top[-1]["overdue_30_plus_paise"]


# ---------------------------------------------------------------- built SPA served by FastAPI

def test_fastapi_serves_built_spa_and_health(client):
    from app.main import STATIC_DIR

    if not (STATIC_DIR / "index.html").is_file():
        pytest.skip("frontend not built; run `npm --prefix frontend run build` first")

    assert client.get("/api/health").status_code == 200

    page = client.get("/")
    assert page.status_code == 200
    assert page.headers["content-type"].startswith("text/html")
    assert '<div id="root"></div>' in page.text

    asset = next(p for p in (STATIC_DIR / "assets").iterdir() if p.suffix == ".js")
    assert client.get(f"/assets/{asset.name}").status_code == 200

    manifest = client.get("/manifest.json")
    assert manifest.status_code == 200 and manifest.json()["start_url"] == "/"
    assert client.get("/sw.js").status_code == 200
    # API routes are never swallowed by the static mount.
    assert client.get("/api/does-not-exist").status_code == 404


# ---------------------------------------------------------------- Phase 3 PWA assets & routing

def _require_build():
    from app.main import STATIC_DIR

    if not (STATIC_DIR / "index.html").is_file():
        pytest.skip("frontend not built; run `npm --prefix frontend run build` first")


@pytest.mark.parametrize("path,content_type", [
    ("/icons/icon-192.png", "image/png"),
    ("/icons/icon-512.png", "image/png"),
    ("/manifest.json", "application/manifest+json"),
    ("/sw.js", "text/javascript"),
])
def test_pwa_files_return_200(client, path, content_type):
    _require_build()
    response = client.get(path)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith(content_type)
    if path == "/sw.js":
        assert response.headers["cache-control"] == "no-cache"
        assert "bolpe-shell-v4" in response.text


def test_service_worker_updates_immediately_and_never_caches_api_responses():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    worker = (root / "frontend" / "public" / "sw.js").read_text(encoding="utf-8")
    main = (root / "frontend" / "src" / "main.jsx").read_text(encoding="utf-8")
    assert "self.skipWaiting()" in worker
    assert "self.clients.claim()" in worker
    assert 'fetch(request, { cache: "no-store" })' in worker
    assert 'url.pathname.startsWith("/api/")' in worker
    assert 'const CACHE = "bolpe-shell-v4"' in worker
    assert 'updateViaCache: "none"' in main
    assert "service worker registration failed" in main


def test_manifest_icons_are_real_pngs_of_declared_size(client):
    _require_build()
    icons = client.get("/manifest.json").json()["icons"]
    pngs = [i for i in icons if i["type"] == "image/png"]
    assert sorted(i["sizes"] for i in pngs) == ["192x192", "512x512"]
    assert all(i["purpose"] == "any maskable" for i in pngs)
    assert any(i["type"] == "image/svg+xml" for i in icons)
    for icon in icons:
        response = client.get(icon["src"])
        assert response.status_code == 200, icon["src"]
        if icon["type"] == "image/png":
            data = response.content
            assert data[:8] == b"\x89PNG\r\n\x1a\n"
            width, height = int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
            assert f"{width}x{height}" == icon["sizes"]


@pytest.mark.parametrize("path", [
    "/assets/missing.js", "/assets/missing", "/icons/missing.png", "/icons/missing",
    "/missing.png", "/some/nested/missing.js", "/api", "/api/unknown",
])
def test_missing_files_are_404_never_index_html(client, path):
    _require_build()
    response = client.get(path)
    assert response.status_code == 404
    assert '<div id="root">' not in response.text


def test_spa_fallback_serves_index_for_app_routes(client):
    _require_build()
    response = client.get("/customers/ledger")
    assert response.status_code == 200
    assert '<div id="root"></div>' in response.text
    assert '<base href="/"' in response.text  # keeps relative asset URLs valid on nested paths
    assert client.post("/api/ledger/commit", json={}).status_code == 422  # API routes still win


# ---------------------------------------------------------------- Phase 4 business Q&A & live Sarvam hooks

import json  # noqa: E402
import logging  # noqa: E402
import re  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402

import httpx  # noqa: E402

FAKE_KEY = "sk-test-DO-NOT-LEAK-9f8e7d"


@pytest.mark.parametrize("question,expected_bits", [
    ("Aaj ka hisaab kya hai?", ["Aaj ₹0 ka udhaar", "Kul baaki ₹7,490 hai, 10 customers par", "Salah:"]),
    ("Pichle hafte ki sale aur margin?", ["Pichhle 7 din mein", "Margin on Sales", "Salah:"]),
    ("Kaunsa item sabse zyada bikta hai?", ["Ab tak sabse zyada Milk bika — 15.5 litre, ₹930"]),
    ("Koi restock suggestion?", ["Milk sabse zyada bik raha hai (15.5 litre ab tak)", "stock check"]),
])
def test_summary_query_mock_answers_from_sql(client, question, expected_bits):
    result = process(client, question)
    assert result["intent"] == "summary_query"
    assert result["status"] == "answer"
    for bit in expected_bits:
        assert bit in result["answer"], (bit, result["answer"])
    assert "profit" not in result["answer"].lower()


def test_summary_mock_answer_tracks_new_entries(client):
    key = process(client, "Arjun Singh ko 2 kilo atta")["idempotency_key"]
    client.post("/api/ledger/commit", json={"idempotency_key": key})
    assert "Aaj ₹80 ka udhaar likha gaya" in process(client, "Aaj ka hisaab kya hai?")["answer"]


def test_mock_summary_numbers_are_all_grounded(client, db):
    from app import ledger_service

    with db() as conn:
        for period in ("today", "last_7_days", "last_30_days"):
            focus = {"period": period, "topics": ["sales", "margin", "top_item", "restock", "outstanding"]}
            m = ledger_service.summary_metrics(conn, 1, period)
            answer, source = voice_pipeline.phrase_summary(m, focus)
            assert source == "template"
            assert voice_pipeline.is_grounded(answer, voice_pipeline.summary_facts(m, focus))


# ---- live-mode harness: real code paths, mocked Sarvam HTTP

@pytest.fixture
def live(client, monkeypatch):
    """Switch to live mode and route all upstream HTTP to a mock Sarvam server."""
    from app import config

    monkeypatch.setattr(config, "MOCK_MODE", False)
    monkeypatch.setattr(config, "SARVAM_API_KEY", FAKE_KEY)
    monkeypatch.setattr(config, "LLM_PROVIDER", "sarvam")
    monkeypatch.setattr(config, "LLM_MODEL", "sarvam-105b")
    monkeypatch.setattr(config, "SARVAM_STT_MODEL", "saaras:v3")
    monkeypatch.setattr(config, "SARVAM_TTS_MODEL", "bulbul:v3")
    state = {"requests": [], "handler": None}

    def transport(request):
        state["requests"].append(request)
        return state["handler"](request)

    monkeypatch.setattr(voice_pipeline, "_client",
                        lambda timeout=None: httpx.Client(transport=httpx.MockTransport(transport), timeout=timeout or 2.5))
    return state


def chat_reply(content):
    return httpx.Response(200, json={"choices": [{"index": 0, "finish_reason": "stop",
                                                  "message": {"role": "assistant", "content": content}}]})


def is_router(body):
    return body["messages"][0]["content"].startswith("You route")


def route_reply(**route):
    return chat_reply(json.dumps(route))


def assert_no_leaks(caplog, *secrets):
    for secret in secrets:
        assert secret not in caplog.text


def test_live_summary_uses_grounded_llm_answer_and_sends_only_metrics(client, live, caplog):
    caplog.set_level(logging.DEBUG)
    question = "Pichle hafte ki sale aur margin?"
    seen = {}

    def handler(request):
        body = json.loads(request.content)
        if is_router(body):
            return route_reply(intent="business_qa")
        seen["body"] = body
        facts = json.loads(body["messages"][1]["content"])
        return chat_reply(json.dumps({"answer": f"{facts['period']} {facts['udhaar_likha']} udhaar aur "
                                                f"{facts['jama_hua']} jama. Margin on Sales {facts['margin_on_sales']}."}))

    live["handler"] = handler
    result = process(client, question)
    assert result["answer"].startswith("Pichhle 7 din mein ₹2,835 udhaar aur ₹2,450 jama")

    assert len(live["requests"]) == 2 and result["source"] == "sarvam-105b"
    request = live["requests"][1]  # the phrasing call, after the routing call
    assert str(request.url) == "https://api.sarvam.ai/v2/chat/completions"
    assert request.headers["api-subscription-key"] == FAKE_KEY
    body = seen["body"]
    assert body["model"] == "sarvam-105b"
    assert body["response_format"] == {"type": "json_object"}
    assert body["reasoning_effort"] is None
    user_payload = body["messages"][1]["content"]
    assert question not in user_payload and "hafte" not in user_payload  # metrics only, never the utterance
    assert set(json.loads(user_payload)) >= {"period", "topics", "udhaar_likha", "margin_on_sales", "tip"}
    assert_no_leaks(caplog, FAKE_KEY, question)


def test_live_aaj_ka_hisaab_reaches_sarvam_chat_and_returns_model_source(client, live):
    def handler(request):
        body = json.loads(request.content)
        if is_router(body):
            return route_reply(intent="business_qa")
        facts = json.loads(body["messages"][1]["content"])
        return chat_reply(json.dumps({"answer": f"{facts['period']} {facts['udhaar_likha']} udhaar likha gaya."}))

    live["handler"] = handler
    result = process(client, "Aaj ka hisaab kya hai?")

    assert result["answer"].startswith("Aaj ₹0")
    assert result["source"] == "sarvam-105b"
    assert [str(request.url) for request in live["requests"]] == [
        "https://api.sarvam.ai/v2/chat/completions",
        "https://api.sarvam.ai/v2/chat/completions",
    ]


@pytest.mark.parametrize("bad_answer", [
    "Pichhle 7 din mein ₹3,000 ka udhaar likha gaya.",  # invented amount
    "Margin on Sales 12% rahi.",                       # invented percentage
    "Aapki bikri 2 guna badh gayi.",                   # invented number
])
def test_live_summary_rejects_hallucinated_numbers(client, live, caplog, bad_answer):
    caplog.set_level(logging.DEBUG)
    live["handler"] = lambda request: chat_reply(json.dumps({"answer": bad_answer}))
    answer = process(client, "Pichle hafte ki sale aur margin?")["answer"]
    assert answer.startswith("Pichhle 7 din mein ₹2,835 ka udhaar likha gaya")  # deterministic template
    assert bad_answer not in answer
    assert "rejected" in caplog.text
    assert_no_leaks(caplog, FAKE_KEY, bad_answer)


@pytest.mark.parametrize("failure", ["http_500", "timeout", "bad_json", "empty_content", "network"])
def test_live_summary_falls_back_on_llm_failure(client, live, monkeypatch, caplog, failure):
    from app import limits

    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(limits, "UPSTREAM_TIMEOUT_SECONDS", 0.3)

    def handler(request):
        if failure == "http_500":
            return httpx.Response(500, json={"error": {
                "code": "service_unavailable", "message": f"bad key {FAKE_KEY}"}})
        if failure == "timeout":
            time.sleep(1.0)
            return chat_reply('{"answer": "late"}')
        if failure == "bad_json":
            return chat_reply("not json at all")
        if failure == "network":
            raise httpx.ConnectError("boom", request=request)
        return httpx.Response(200, json={"choices": [{"index": 0, "finish_reason": "length",
                                                      "message": {"role": "assistant", "content": None}}]})

    live["handler"] = handler
    started = time.perf_counter()
    result = process(client, "Aaj ka hisaab kya hai?")
    assert time.perf_counter() - started < 1.0  # hard deadline, not the slow upstream
    assert result["answer"].startswith("Aaj ₹0 ka udhaar likha gaya")
    if failure == "http_500":
        assert any("HTTP 500 Internal Server Error, code service_unavailable" in record.getMessage()
                   and record.levelno == logging.WARNING for record in caplog.records)
    if failure == "empty_content":
        assert "empty assistant content" in caplog.text
    assert_no_leaks(caplog, FAKE_KEY, "Aaj ka hisaab")


@pytest.mark.parametrize("call,args", [
    (voice_pipeline._sarvam_stt, (b"audio", "v.wav", "audio/wav", "hi-IN")),
    (voice_pipeline._chat_object, ("system", "private speech", 20)),
    (voice_pipeline._sarvam_tts, ("private speech", "hi-IN", "priya")),
])
def test_provider_error_payloads_are_logged_at_warning_without_secrets(client, live, caplog, call, args):
    caplog.set_level(logging.WARNING)
    live["handler"] = lambda request: httpx.Response(200, json={
        "error": {"code": "provider_error_42", "message": f"{FAKE_KEY} private speech"},
    })

    assert voice_pipeline._with_deadline(call, *args) is None
    record = next(record for record in caplog.records if "provider_error_42" in record.getMessage())
    assert record.levelno == logging.WARNING
    assert "HTTP 200 OK" in record.getMessage()
    assert FAKE_KEY not in caplog.text
    assert "private speech" not in caplog.text


def _wav(seconds=1.0, rate=8000):
    data = b"\x00\x00" * int(rate * seconds)
    fmt = (b"fmt " + (16).to_bytes(4, "little") + (1).to_bytes(2, "little") + (1).to_bytes(2, "little")
           + rate.to_bytes(4, "little") + (rate * 2).to_bytes(4, "little") + (2).to_bytes(2, "little")
           + (16).to_bytes(2, "little"))
    body = b"WAVE" + fmt + b"data" + len(data).to_bytes(4, "little") + data
    return b"RIFF" + len(body).to_bytes(4, "little") + body


def test_live_stt_payload_and_success(client, live, caplog):
    caplog.set_level(logging.DEBUG)
    spoken = "Ramesh Gupta ka kitna baaki hai"
    live["handler"] = lambda request: httpx.Response(200, json={"request_id": "r1", "transcript": spoken,
                                                                "language_code": "hi-IN"})
    response = client.post("/api/voice/process-audio", files={"file": ("v.wav", _wav(), "audio/wav")},
                           data={"language": "hi-IN"})
    assert response.status_code == 200
    assert response.json()["answer"] == "Ramesh Gupta ka ₹1,315 baaki hai."

    request = live["requests"][0]
    assert str(request.url) == "https://api.sarvam.ai/speech-to-text"
    assert request.headers["api-subscription-key"] == FAKE_KEY
    assert request.headers["content-type"].startswith("multipart/form-data")
    form = request.read()
    # Voice Language "auto" (the default): Sarvam detects the language itself.
    for part in (b'name="model"', b"saaras:v3", b'name="language_code"', b"unknown", b'name="file"'):
        assert part in form
    assert_no_leaks(caplog, FAKE_KEY, spoken)


@pytest.mark.parametrize("status", [401, 500])
def test_live_stt_failure_falls_back_to_text(client, live, caplog, status):
    caplog.set_level(logging.DEBUG)
    live["handler"] = lambda request: httpx.Response(status, json={"detail": "nope"})
    result = client.post("/api/voice/process-audio", files={"file": ("v.wav", _wav(), "audio/wav")},
                         data={"language": "hi-IN"}).json()
    assert result["status"] == "retry"
    assert result["fallback"] == "text"
    assert result["stt_error"] is True
    assert result["prompt"] == voice_pipeline.STT_ERROR_PROMPT
    assert f"HTTP {status}" in caplog.text
    assert_no_leaks(caplog, FAKE_KEY)


def test_live_stt_out_of_credits_says_so_instead_of_asking_to_speak_again(client, live, caplog):
    caplog.set_level(logging.DEBUG)
    live["handler"] = lambda request: httpx.Response(402, json={"error": {
        "code": "insufficient_quota_error", "message": "Insufficient credits.\nPlease top up."}})
    result = client.post("/api/voice/process-audio", files={"file": ("v.wav", _wav(), "audio/wav")},
                         data={"language": "hi-IN"}).json()
    assert result["status"] == "retry" and result["stt_error"] is True
    assert "Awaaz" not in result["prompt"]
    line = next(r.getMessage() for r in caplog.records if "_sarvam_stt" in r.getMessage())
    assert line == "upstream call failed (_sarvam_stt): HTTP 402 Payment Required, code insufficient_quota_error"
    assert "Insufficient credits" not in caplog.text
    assert_no_leaks(caplog, FAKE_KEY, "Insufficient credits")


def test_live_stt_error_messages_stay_out_of_chat_and_tts_logs(client, live, neural, caplog):
    caplog.set_level(logging.DEBUG)
    live["handler"] = lambda request: httpx.Response(400, json={"error": {
        "code": "invalid_request_error", "message": "bad text: Ramesh Gupta ka baaki"}})
    client.post("/api/voice/speak", json={"text": "Ramesh Gupta ka baaki", "language": "hi-IN"})
    assert "HTTP 400" in caplog.text and "Ramesh" not in caplog.text


def test_live_stt_silence_asks_to_speak_again(client, live, caplog):
    caplog.set_level(logging.DEBUG)
    live["handler"] = lambda request: httpx.Response(200, json={"request_id": "req-9", "transcript": "  "})
    result = client.post("/api/voice/process-audio", files={"file": ("v.wav", _wav(), "audio/wav")},
                         data={"language": "hi-IN"}).json()
    assert result["status"] == "retry" and result["fallback"] == "text"
    assert result["prompt"] == voice_pipeline.RETRY_PROMPT + " ya text likhiye"
    assert "stt_error" not in result
    assert "empty transcript (request_id req-9" in caplog.text


def test_live_stt_rejects_audio_over_15_seconds_before_upload(client, live):
    live["handler"] = lambda request: pytest.fail("audio over the limit must not be uploaded")
    response = client.post("/api/voice/process-audio", files={"file": ("v.wav", _wav(seconds=16), "audio/wav")},
                           data={"language": "hi-IN"})
    assert response.status_code == 413


def test_live_tts_payload_success_and_fallback(client, live, neural, caplog):
    caplog.set_level(logging.DEBUG)
    text = "Ramesh Gupta ka ₹1,315 baaki hai."
    live["handler"] = lambda request: httpx.Response(200, json={"request_id": "r2", "audios": ["UklGRg=="]})
    ok = client.post("/api/voice/speak", json={"text": text, "language": "hi-IN"}).json()
    assert ok == {"fallback": None, "audio_base64": "UklGRg==", "content_type": "audio/wav"}

    request = live["requests"][0]
    assert str(request.url) == "https://api.sarvam.ai/text-to-speech"
    assert request.headers["api-subscription-key"] == FAKE_KEY
    assert json.loads(request.content) == {"text": text, "language_code": "hi-IN", "model": "bulbul:v3", "speaker": "priya",
                                           "output_audio_codec": "mp3", "pace": 1.1}

    live["handler"] = lambda request: httpx.Response(503)
    other = "Karthik ka ₹240 baaki hai."  # a new sentence: the one above is cached now
    assert client.post("/api/voice/speak", json={"text": other}).json()["content_type"] == "audio/mpeg"
    assert_no_leaks(caplog, FAKE_KEY, text, other)


def test_live_router_rescues_an_utterance_the_parser_cannot_read(client, live, caplog):
    caplog.set_level(logging.DEBUG)
    odd = "arre woh graph wali cheez saamne lao"

    def handler(request):
        body = json.loads(request.content)
        assert body["response_format"] == {"type": "json_object"}
        assert body["model"] == "sarvam-105b" and body["reasoning_effort"] is None
        assert body["messages"][1]["content"] == odd
        return route_reply(intent="navigate", tab="analytics")

    live["handler"] = handler
    result = process(client, odd)
    assert [str(r.url) for r in live["requests"]] == ["https://api.sarvam.ai/v2/chat/completions"]
    assert (result["intent"], result["navigate_to"], result["source"]) == ("navigate", "analytics", "sarvam-105b")
    assert_no_leaks(caplog, FAKE_KEY, odd)


def test_zero_key_defaults_stay_mock(client):
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    assert re.search(r"^MOCK_MODE=true$", (root / ".env.example").read_text(encoding="utf-8"), re.M)
    assert "MOCK_MODE: ${MOCK_MODE:-true}" in (root / "docker-compose.yml").read_text(encoding="utf-8")
    assert client.get("/api/health").json()["mock_mode"] is True


# ---------------------------------------------------------------- regressions: rate lock, draft scrub, reminder intent

RATE_CHANGED = "Item rate changed — please preview and confirm again"


def set_rate(client, item_name, paise):
    item = next(i for i in client.get("/api/items").json() if i["name"] == item_name)
    assert client.patch(f"/api/items/{item['id']}", json={"unit_price_paise": paise}).status_code == 200


def commit_key(client, key, **extra):
    return client.post("/api/ledger/commit", json={"idempotency_key": key, **extra})


def ledger_count(db):
    with db() as conn:
        return conn.execute("SELECT COUNT(*) FROM ledger_entries WHERE shop_id = 1").fetchone()[0]


@pytest.mark.parametrize("new_rate", [9_900, 100, None])
def test_rate_edit_after_preview_never_changes_committed_total(client, db, new_rate):
    preview = process(client, "Arjun Singh ko 1 kilo atta")
    assert preview["totals"]["credit_sale_paise"] == 4_000
    set_rate(client, "Atta", new_rate)
    before = ledger_count(db)

    for _ in range(2):  # blindly retrying never gets through
        refused = commit_key(client, preview["idempotency_key"])
        assert refused.status_code == 409
        assert refused.json()["detail"] == RATE_CHANGED
    assert ledger_count(db) == before
    assert customer_by_name(client, "Arjun Singh")["balance_paise"] == 100_000

    # Previewing again shows the new state; only then can it be saved, at exactly that amount.
    again = client.post("/api/voice/resolve", json={"idempotency_key": preview["idempotency_key"]}).json()
    if new_rate is None:
        assert again["status"] == "needs_amount"
        assert commit_key(client, preview["idempotency_key"]).status_code == 409
    else:
        assert again["totals"]["credit_sale_paise"] == new_rate
        saved = commit_key(client, preview["idempotency_key"])
        assert saved.status_code == 200
        assert sum(e["amount_paise"] for e in saved.json()["entries"]) == new_rate
    assert_ledger_consistent(db)


def test_rate_lock_covers_drafts_that_became_ready_through_resolve(client):
    draft = process(client, "Ramesh ko 1 kilo atta")
    gupta = customer_by_name(client, "Ramesh Gupta")
    ready = client.post("/api/voice/resolve", json={
        "idempotency_key": draft["idempotency_key"], "customer_id": gupta["id"]}).json()
    assert ready["totals"]["credit_sale_paise"] == 4_000
    set_rate(client, "Atta", 5_000)
    assert commit_key(client, draft["idempotency_key"]).json()["detail"] == RATE_CHANGED


def test_unrelated_or_explicit_amounts_are_not_blocked_by_rate_edits(client):
    other_item = process(client, "Arjun Singh ko 1 kilo atta")
    spoken_amount = process(client, "Arjun Singh ko 500 rupaye udhaar")
    entered = process(client, "Priya Nair ko 1 litre sunflower oil")
    client.post("/api/voice/resolve", json={"idempotency_key": entered["idempotency_key"], "amounts": {"0": 22_000}})
    set_rate(client, "Cheeni", 9_900)
    set_rate(client, "Sunflower Oil", 30_000)
    for key, total in ((other_item, 4_000), (spoken_amount, 50_000), (entered, 22_000)):
        saved = commit_key(client, key["idempotency_key"])
        assert saved.status_code == 200, saved.text
        assert sum(e["amount_paise"] for e in saved.json()["entries"]) == total


def test_replaying_a_committed_draft_ignores_later_rate_edits(client):
    key = process(client, "Arjun Singh ko 1 kilo atta")["idempotency_key"]
    first = commit_key(client, key).json()
    set_rate(client, "Atta", 9_900)
    replay = commit_key(client, key).json()
    assert replay["replayed"] is True and replay["group_id"] == first["group_id"]


def all_drafts(db):
    with db() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT idempotency_key, draft_json, status FROM pending_entries WHERE shop_id = 1")]


def test_anonymize_scrubs_pending_entries(client, db):
    new_details = {"customer_phone": "9000012345", "create_customer": True}
    # Three drafts made before the customer existed: committed, still pending, and cancelled.
    committed = process(client, "Mahesh ko dedh kilo atta likh do")["idempotency_key"]
    pending = process(client, "Mahesh ko 1 kilo cheeni likh do")["idempotency_key"]
    cancelled = process(client, "mahesh ko 2 kilo cheeni likh do")["idempotency_key"]
    for key in (committed, pending, cancelled):
        assert client.post("/api/voice/resolve", json={"idempotency_key": key, **new_details}).status_code == 200
    client.post("/api/ledger/cancel", json={"idempotency_key": cancelled})
    mahesh = commit_key(client, committed).json()["customer"]
    # An unrelated person's draft must be left alone.
    other = process(client, "Suresh ko 1 kilo atta likh do")["idempotency_key"]
    # A later pending draft that targets the customer by id.
    targeted = process(client, "Mahesh ko 1 kilo atta")["idempotency_key"]

    assert client.delete(f"/api/customers/{mahesh['id']}?confirm=true", headers=PIN).status_code == 200

    drafts = {d["idempotency_key"]: d for d in all_drafts(db)}
    stored = " ".join(d["draft_json"] for d in drafts.values()).casefold()
    assert "mahesh" not in stored and "9000012345" not in stored
    for key in (committed, pending, cancelled):
        saved_draft = json.loads(drafts[key]["draft_json"])
        assert saved_draft["new_customer_name"] == "[deleted]"
        assert saved_draft["customer_phone"] == "[deleted]"
    assert drafts[committed]["status"] == "committed"
    assert drafts[pending]["status"] == drafts[targeted]["status"] == "cancelled"
    assert json.loads(drafts[other]["draft_json"])["new_customer_name"] == "Suresh"
    assert drafts[other]["status"] == "pending"

    # A scrubbed draft can never recreate a customer.
    assert commit_key(client, pending).status_code == 409
    assert client.post("/api/voice/resolve", json={"idempotency_key": pending, "create_customer": True}).status_code == 409
    assert not [c for c in client.get("/api/customers").json() if c["name"] in ("Mahesh", "[deleted]")]
    assert_ledger_consistent(db)


def test_refused_anonymize_leaves_drafts_untouched(client, db):
    key = process(client, "Mahesh ko 1 kilo cheeni likh do")["idempotency_key"]
    client.post("/api/voice/resolve", json={"idempotency_key": key, "create_customer": True})
    mahesh = commit_key(client, key).json()["customer"]
    before = all_drafts(db)
    assert client.delete(f"/api/customers/{mahesh['id']}", headers=PIN).status_code == 409  # balance not zero
    assert client.delete(f"/api/customers/{mahesh['id']}?confirm=true", headers=WRONG_PIN).status_code == 401
    assert all_drafts(db) == before


def test_reminder_intent_survives_disambiguation(client, db):
    gupta = customer_by_name(client, "Ramesh Gupta")
    asked = process(client, "Ramesh ko reminder bhejo")
    assert (asked["intent"], asked["status"]) == ("send_reminder", "disambiguate")
    assert asked["idempotency_key"]
    before = ledger_count(db)

    picked = client.post("/api/voice/resolve", json={
        "idempotency_key": asked["idempotency_key"], "customer_id": gupta["id"]})
    assert picked.status_code == 200
    body = picked.json()
    assert (body["intent"], body["status"]) == ("send_reminder", "answer")
    assert body["customer"]["id"] == gupta["id"]
    assert body["reminder"]["wa_link"].startswith("https://wa.me/919000000001?text=")
    preview = client.get(f"/api/customers/{gupta['id']}/reminder").json()
    assert body["reminder"]["wa_link"] == preview["wa_link"]

    refused = commit_key(client, asked["idempotency_key"])  # a reminder is never a ledger entry
    assert refused.status_code == 409
    assert ledger_count(db) == before


def test_reminder_resolve_handles_no_phone_and_rejects_bad_choices(client):
    key = process(client, "Ramesh ko reminder bhejo")["idempotency_key"]
    yadav = customer_by_name(client, "Ramesh Yadav")
    body = client.post("/api/voice/resolve", json={"idempotency_key": key, "customer_id": yadav["id"]}).json()
    assert body["intent"] == "send_reminder"
    assert body["reminder"]["wa_link"] is None and "phone number save nahi" in body["answer"]
    outsider = customer_by_name(client, "Priya Nair")
    for bad in ({"customer_id": outsider["id"]}, {"create_customer": True}, {}):
        assert client.post("/api/voice/resolve", json={"idempotency_key": key, **bad}).status_code == 422


# ---------------------------------------------------------------- Improvement Phase 1: voice-first


def settings_of(client):
    body = client.get("/api/settings").json()
    return body["voice_gender"], body["preferred_language"]


def summary(client):
    return client.get("/api/analytics/summary").json()


def balances(client):
    return {c["id"]: c["balance_paise"] for c in client.get("/api/customers").json()}


# ---- safe seed phone numbers

def test_seed_phones_use_only_the_fictional_test_series(client, db):
    phones = {c["name"]: c["phone"] for c in client.get("/api/customers").json()}
    assert phones.pop("Ramesh Yadav") is None
    assert len(phones) == 11
    allowed = {f"9190000000{n:02d}" for n in range(1, 13)}
    assert set(phones.values()) <= allowed and len(set(phones.values())) == 11
    assert phones["Ramesh Gupta"] == "919000000001"
    assert phones["Anjali Verma"] == "919000000012"
    link = client.get(f"/api/customers/{customer_by_name(client, 'Ramesh Gupta')['id']}/reminder").json()["wa_link"]
    assert link.startswith("https://wa.me/919000000001?text=")


# ---- cash sales

@pytest.mark.parametrize("utterance,item,quantity_milli,total", [
    ("Cash mein 2 kilo cheeni biki", "Cheeni", 2_000, 9_000),
    ("Sold 3 litre milk cash", "Milk", 3_000, 18_000),
    ("Cash sale 150", None, None, 15_000),
    ("Nakad 1 kilo atta becha", "Atta", 1_000, 4_000),
    ("कैश में 2 किलो चीनी बिकी", "Cheeni", 2_000, 9_000),
    ("Cash mein 2 kilo cheeni biki, 90 rupaye mile", "Cheeni", 2_000, 9_000),
])
def test_cash_sale_commands_preview_without_a_customer(client, utterance, item, quantity_milli, total):
    result = process(client, utterance)
    assert (result["intent"], result["status"]) == ("cash_sale", "ready"), result
    assert result["customer"] is None and result["projected_balance_paise"] is None
    assert result["totals"] == {"credit_sale_paise": 0, "payment_paise": 0, "cash_sale_paise": total}
    assert result["prompt"].startswith("Cash Sale — No Udhaar") and result["prompt"].endswith("Confirm karein?")
    assert [(l["item_name"], l["quantity_milli"]) for l in result["lines"]] == [(item, quantity_milli)]


@pytest.mark.parametrize("utterance,intent", [
    ("Ramesh Gupta ne 500 cash diye", "payment_received"),
    ("Ramesh Gupta se 500 cash mile", "payment_received"),
    ("Priya Nair paid 300 cash", "payment_received"),
    ("Ramesh Gupta ka 500 cash jama", "payment_received"),
    ("Arjun ko 200 cash udhaar", "credit_sale"),
    ("500 cash diye", "payment_received"),
    ("aaj ki cash bikri kitni hui", "summary_query"),
])
def test_cash_wording_never_hides_a_khata_entry(client, db, utterance, intent):
    customers, items = catalogs(db)
    assert voice_pipeline.parse_utterance(utterance, customers, items).intent == intent


def test_cash_sale_rollups_update_without_touching_balances(client, db):
    before_balances, before = balances(client), summary(client)
    hero_before = {i["name"]: i for i in before["top_items"]}
    key = process(client, "Cash mein 20 kilo cheeni biki")["idempotency_key"]
    saved = client.post("/api/ledger/commit", json={"idempotency_key": key}).json()
    assert saved["customer"] is None and saved["balance_paise"] is None
    assert [(e["entry_type"], e["amount_paise"], e["customer_id"]) for e in saved["entries"]] == [
        ("cash_sale", 90_000, None)]

    after = summary(client)
    assert balances(client) == before_balances
    assert after["total_outstanding_paise"] == before["total_outstanding_paise"]
    assert after["aging"] == before["aging"]
    for window in ("today", "last_7_days", "last_30_days"):
        assert after[window]["cash_sales_paise"] == before[window]["cash_sales_paise"] + 90_000
        assert after[window]["total_sales_paise"] == before[window]["total_sales_paise"] + 90_000
        assert after[window]["credit_sales_paise"] == before[window]["credit_sales_paise"]
        assert after[window]["payments_paise"] == before[window]["payments_paise"]
    # Margin on Sales: 20 kg x (45 - 40) = 100 rupees more.
    margin = after["margin_on_sales"]["margin_paise"] - before["margin_on_sales"]["margin_paise"]
    assert margin == 10_000
    top = after["top_items"][0]
    assert top["name"] == "Cheeni"
    assert top["sales_paise"] == hero_before["Cheeni"]["sales_paise"] + 90_000
    assert top["quantity_milli"] == hero_before["Cheeni"]["quantity_milli"] + 20_000
    assert_ledger_consistent(db)

    # Still visible in the feed and in the CSV backup.
    feed = client.get("/api/ledger?limit=1").json()[0]
    assert (feed["customer_name"], feed["entry_type"]) == ("Cash Sale", "cash_sale")
    csv_text = client.get("/api/export/csv", headers=PIN).text
    assert "Cash Sale,cash_sale,900.00,Cheeni,20000" in csv_text


def test_cash_sale_undo_restores_every_rollup(client, db):
    before = summary(client)
    key = process(client, "Sold 3 litre milk cash")["idempotency_key"]
    group = client.post("/api/ledger/commit", json={"idempotency_key": key}).json()["group_id"]
    assert client.post("/api/ledger/commit", json={"idempotency_key": key}).json()["replayed"] is True
    undone = client.post(f"/api/ledger/undo/{group}")
    assert undone.status_code == 200
    assert undone.json()["customer"] is None
    assert summary(client) == before
    assert client.post(f"/api/ledger/undo/{group}").status_code == 409
    assert_ledger_consistent(db)


def test_spoken_summary_includes_cash_sales(client):
    key = process(client, "Cash sale 150")["idempotency_key"]
    client.post("/api/ledger/commit", json={"idempotency_key": key})
    answer = process(client, "aaj ki bikri kitni hui")["answer"]
    assert "Cash bikri ₹150, kul bikri ₹150." in answer


def test_manual_cash_sale_fallback(client, db):
    items = {i["name"]: i["id"] for i in client.get("/api/items").json()}
    draft = client.post("/api/ledger/cash-draft", json={"item_id": items["Cheeni"], "quantity_milli": 500}).json()
    assert (draft["intent"], draft["status"], draft["totals"]["cash_sale_paise"]) == ("cash_sale", "ready", 2_250)
    assert draft["speech_text"]
    assert client.post("/api/ledger/commit", json={"idempotency_key": draft["idempotency_key"]}).status_code == 200
    amount_only = client.post("/api/ledger/cash-draft", json={"amount_paise": 5_000}).json()
    assert amount_only["status"] == "ready"
    oil = client.post("/api/ledger/cash-draft", json={"item_id": items["Sunflower Oil"]}).json()
    assert oil["status"] == "needs_amount"
    resolved = client.post("/api/voice/resolve", json={
        "idempotency_key": oil["idempotency_key"], "amounts": {"0": 22_000}}).json()
    assert resolved["status"] == "ready"
    for bad in ({}, {"quantity_milli": 5}, {"amount_paise": -1}, {"item_id": items["Atta"], "quantity_milli": 0}):
        assert client.post("/api/ledger/cash-draft", json=bad).status_code == 422
    assert client.post("/api/ledger/cash-draft", json={"item_id": 999}).status_code == 404
    gupta = customer_by_name(client, "Ramesh Gupta")
    assert client.post("/api/voice/resolve", json={
        "idempotency_key": amount_only["idempotency_key"], "customer_id": gupta["id"]}).status_code == 422
    assert_ledger_consistent(db)


def test_cash_sale_is_protected_by_the_rate_lock(client):
    key = process(client, "Cash mein 1 kilo atta biki")["idempotency_key"]
    set_rate(client, "Atta", 9_900)
    refused = client.post("/api/ledger/commit", json={"idempotency_key": key})
    assert refused.status_code == 409 and refused.json()["detail"] == RATE_CHANGED


@pytest.mark.parametrize("entry_type,amount,customer", [
    ("cash_sale", 100, 1), ("cash_sale", -100, None), ("credit_sale", 100, None), ("payment_received", -100, None),
])
def test_schema_rejects_malformed_entries(client, db, entry_type, amount, customer):
    with db() as conn, pytest.raises(sqlite3.IntegrityError):
        conn.execute("""INSERT INTO ledger_entries (shop_id, customer_id, group_id, entry_type, amount_paise, created_at)
                        VALUES (1, ?, 'x', ?, ?, '2026-01-01T00:00:00+00:00')""", (customer, entry_type, amount))


def test_old_database_migrates_without_losing_history(tmp_path, monkeypatch):
    """A database from the previous build (NOT NULL customer, no cash columns) upgrades in place."""
    from app import config, database, limits

    path = tmp_path / "old.db"
    monkeypatch.setattr(config, "DATABASE_PATH", str(path))
    monkeypatch.setattr(limits, "BCRYPT_ROUNDS", 4)
    old_ledger = (
        database.LEDGER_TABLE.format(name="ledger_entries")
        .replace("customer_id INTEGER REFERENCES customers(id)",
                 "customer_id INTEGER NOT NULL REFERENCES customers(id)")
        .replace("'payment_received', 'cash_sale', 'reversal'", "'payment_received', 'reversal'")
        .replace("""        OR (entry_type = 'cash_sale' AND amount_paise > 0 AND reversal_of_id IS NULL
            AND customer_id IS NULL)
""", "")
    )
    assert "'cash_sale'" not in old_ledger
    old_schema = database.SCHEMA
    for column in ("voice_gender TEXT NOT NULL DEFAULT 'female' CHECK (voice_gender IN ('female', 'male')),",
                   "preferred_language TEXT NOT NULL DEFAULT 'auto'\n"
                   "        CHECK (preferred_language IN ('auto', 'en-IN', 'hi-IN', 'ta-IN')),",
                   "cash_sales_paise INTEGER NOT NULL DEFAULT 0,"):
        assert column in old_schema
        old_schema = old_schema.replace(column, "")

    raw = sqlite3.connect(path)
    raw.executescript(old_schema + old_ledger + ";")
    stamp = "2026-01-01T00:00:00+00:00"
    raw.execute("INSERT INTO shops (id, name, owner_name, pin_hash, created_at) VALUES (1, 'S', 'O', 'h', ?)", (stamp,))
    raw.execute("INSERT INTO customers (id, shop_id, name, balance_paise, created_at, updated_at) "
                "VALUES (7, 1, 'Old Customer', 500, ?, ?)", (stamp, stamp))
    rows = [(1, "g1", "credit_sale", 800, None), (2, "g2", "payment_received", -300, None),
            (3, "g3", "credit_sale", 100, None), (4, "g4", "reversal", -100, 3)]
    for row_id, group, kind, amount, reversal_of in rows:
        raw.execute("INSERT INTO ledger_entries (id, shop_id, customer_id, group_id, entry_type, amount_paise, "
                    "reversal_of_id, created_at) VALUES (?, 1, 7, ?, ?, ?, ?, ?)",
                    (row_id, group, kind, amount, reversal_of, stamp))
    raw.commit()
    raw.close()

    database.initialize_db()
    database.initialize_db()  # idempotent

    with database.connect() as conn:
        kept = [tuple(r) for r in conn.execute(
            "SELECT id, group_id, entry_type, amount_paise, reversal_of_id FROM ledger_entries ORDER BY id")]
        assert kept == rows
        assert ledger_store.balance_mismatches(conn, 1) == []
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        shop = conn.execute("SELECT voice_gender, preferred_language FROM shops").fetchone()
        assert tuple(shop) == ("female", "auto")
        with database.write_tx(conn):
            ledger_store.insert_group(conn, 1, None, [{"entry_type": "cash_sale", "amount_paise": 250}],
                                      timeutil.now_utc())
        names = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE tbl_name = 'ledger_entries'")}
        assert {"ledger_customer", "ledger_group"} <= names
        with pytest.raises(sqlite3.IntegrityError):  # self-referencing FK survived the rename
            conn.execute("INSERT INTO ledger_entries (shop_id, customer_id, group_id, entry_type, amount_paise, "
                         "reversal_of_id, created_at) VALUES (1, 7, 'z', 'reversal', -1, 999, ?)", (stamp,))


# ---- voice gender & language

def test_voice_settings_defaults_and_patch(client):
    assert settings_of(client) == ("female", "auto")
    assert client.patch("/api/settings/voice", json={"voice_gender": "male"}).json() == {
        "voice_gender": "male", "preferred_language": "auto"}
    assert client.patch("/api/settings/voice", json={"preferred_language": "ta-IN"}).status_code == 200
    assert settings_of(client) == ("male", "ta-IN")
    for bad in ({}, {"voice_gender": "robot"}, {"preferred_language": "fr-FR"}, {"pin": "0000"},
                {"voice_gender": "male", "pin_hash": "x"}):
        assert client.patch("/api/settings/voice", json=bad).status_code == 422
    assert settings_of(client) == ("male", "ta-IN")


@pytest.mark.parametrize("utterance,language", [
    ("Sold 3 litre milk cash", "en-IN"),
    ("Cash sale 150", "en-IN"),
    ("Cash mein 2 kilo cheeni biki", "hi-IN"),
    ("Mahesh ko dedh kilo atta likh do", "hi-IN"),
    ("रमेश गुप्ता ने ५०० रुपये जमा किए", "hi-IN"),
    ("கார்த்திக் இரண்டு கிலோ சர்க்கரை", "ta-IN"),
])
def test_auto_reply_language_follows_input(client, utterance, language):
    result = process(client, utterance)
    assert (result["reply_language"], result["voice_gender"]) == (language, "female")


def test_preferred_language_and_gender_override_detection(client):
    client.patch("/api/settings/voice", json={"preferred_language": "en-IN", "voice_gender": "male"})
    result = process(client, "Karthik ko 1 kilo atta likh do")
    assert (result["reply_language"], result["voice_gender"]) == ("en-IN", "male")
    assert result["speech_text"] == "Karthik Raman: 1 kg Atta, 40 rupees on credit. Please confirm. Say yes or no."
    assert result["prompt"].endswith("Confirm karein?")  # on-screen text is unchanged
    client.patch("/api/settings/voice", json={"preferred_language": "hi-IN"})
    hindi = process(client, "Sold 1 litre milk cash")
    assert hindi["reply_language"] == "hi-IN"
    assert "60 rupaye" in hindi["speech_text"] and "₹" not in hindi["speech_text"]
    assert hindi["speech_text"].endswith("Confirm karein? Haan ya nahi boliye.")


def test_resolve_keeps_reply_language(client):
    first = process(client, "Ramesh ko 1 kilo cheeni likh do")
    gupta = customer_by_name(client, "Ramesh Gupta")
    ready = client.post("/api/voice/resolve", json={
        "idempotency_key": first["idempotency_key"], "customer_id": gupta["id"]}).json()
    assert (ready["status"], ready["reply_language"], ready["voice_gender"]) == ("ready", "hi-IN", "female")
    assert ready["speech_text"]


def test_english_speech_covers_edge_statuses(client):
    client.patch("/api/settings/voice", json={"preferred_language": "en-IN"})
    expected = {
        "Ramesh ko aadha kilo toor dal likh do": "Which one: Ramesh Gupta (B-12) or Ramesh Yadav (doodh)?",
        "Mahesh ko dedh kilo atta likh do": "Mahesh is not in your list. Add as a new customer?",
        "Priya Nair ko 1 litre sunflower oil": "There is no saved rate for Sunflower Oil. How many rupees?",
        "Ramesh Gupta ka kitna baaki hai": "Ramesh Gupta has 1,315 rupees due.",
    }
    for utterance, speech in expected.items():
        assert process(client, utterance)["speech_text"] == speech
    advance = process(client, "Ramesh Yadav ne 800 rupaye diye")["speech_text"]
    assert "advance balance of 200 rupees" in advance and advance.endswith("Please confirm. Say yes or no.")


@pytest.mark.parametrize("gender,speaker", [("female", "priya"), ("male", "shubh")])
def test_live_tts_maps_gender_to_sarvam_speaker(client, live, gender, speaker):
    client.patch("/api/settings/voice", json={"voice_gender": gender})
    live["handler"] = lambda request: httpx.Response(200, json={"audios": ["UklGRg=="]})
    assert client.post("/api/voice/speak", json={"text": "Namaste", "language": "ta-IN"}).status_code == 200
    body = json.loads(live["requests"][-1].content)
    assert (body["speaker"], body["language_code"], body["model"]) == (speaker, "ta-IN", "bulbul:v3")
    other = "male" if gender == "female" else "female"
    client.post("/api/voice/speak", json={"text": "Hello", "language": "en-IN", "voice_gender": other})
    assert json.loads(live["requests"][-1].content)["speaker"] == {"male": "shubh", "female": "priya"}[other]


# ---- hands-free confirmation replies

@pytest.mark.parametrize("reply,decision", [
    ("haan", "confirm"), ("yes", "confirm"), ("likho", "confirm"), ("haan ji likh do", "confirm"),
    ("हाँ", "confirm"), ("लिखो", "confirm"), ("ஆமா", "confirm"),
    ("nahi", "cancel"), ("cancel", "cancel"), ("नहीं", "cancel"), ("mat likho", "cancel"),
    ("do not save", "cancel"), ("வேண்டாம்", "cancel"),
    ("haan nahi", "unclear"), ("nahi 5 kilo", "unclear"), ("confirm karein", "unclear"),
    ("Ramesh ko 500", "unclear"), ("kar do", "unclear"), ("do kilo", "unclear"),
])
def test_confirm_reply_classification(client, db, reply, decision):
    with db() as conn:
        drafts_before = conn.execute("SELECT COUNT(*) FROM pending_entries").fetchone()[0]
    assert client.post("/api/voice/confirm-reply", json={"text": reply}).json() == {"decision": decision}
    with db() as conn:  # classification never creates drafts or entries
        assert conn.execute("SELECT COUNT(*) FROM pending_entries").fetchone()[0] == drafts_before


# ---- voice navigation & settings

@pytest.mark.parametrize("utterance,tab", [
    ("Home dikhao", "home"), ("Customers kholo", "customers"), ("Analytics dikhao", "analytics"),
    ("Settings kholo", "settings"), ("होम दिखाओ", "home"), ("open analytics page", "analytics"),
])
def test_voice_navigation(client, utterance, tab):
    result = process(client, utterance)
    assert (result["intent"], result["status"], result["navigate_to"]) == ("navigate", "action", tab)
    assert result["idempotency_key"] is None and result["speech_text"]


@pytest.mark.parametrize("utterance,expected", [
    ("Male voice lagao", ("male", "auto")),
    ("Speak in English", ("female", "en-IN")),
    ("Switch to Hindi", ("female", "hi-IN")),
    ("Switch to Tamil", ("female", "ta-IN")),
])
def test_voice_changes_voice_settings(client, utterance, expected):
    result = process(client, utterance)
    assert (result["intent"], result["status"]) == ("set_voice", "action")
    assert settings_of(client) == expected
    assert result["voice_gender"] == expected[0]
    if expected[1] != "auto":
        assert result["reply_language"] == expected[1]


def test_female_voice_command_switches_back(client):
    process(client, "Male voice lagao")
    assert process(client, "Female voice chuno")["voice_gender"] == "female"
    assert settings_of(client) == ("female", "auto")


def test_noisy_command_changes_nothing(client):
    assert process(client, "Male voice lagao", confidence=0.4)["status"] == "retry"
    assert settings_of(client) == ("female", "auto")


def test_voice_csv_export_still_requires_the_pin(client):
    result = process(client, "CSV export karo")
    assert (result["intent"], result["export_csv"]) == ("export_csv", True)
    assert "entry_id" not in json.dumps(result)  # no ledger data comes back over voice
    assert client.get("/api/export/csv").status_code == 401


@pytest.mark.parametrize("utterance", [
    "PIN badlo 5678", "change my pin to 4321", "naya PIN 9999 set karo", "mera pin 1111 karo", "पिन बदलो",
])
def test_voice_can_never_change_the_pin(client, db, utterance):
    with db() as conn:
        before_hash = conn.execute("SELECT pin_hash FROM shops").fetchone()[0]
        before_drafts = conn.execute("SELECT COUNT(*) FROM pending_entries").fetchone()[0]
    result = process(client, utterance)
    assert (result["intent"], result["status"]) == ("pin_change_blocked", "action")
    assert not re.search(r"\d{4}", json.dumps({k: result[k] for k in ("prompt", "speech_text")}))
    with db() as conn:
        assert conn.execute("SELECT pin_hash FROM shops").fetchone()[0] == before_hash
        assert conn.execute("SELECT COUNT(*) FROM pending_entries").fetchone()[0] == before_drafts
    assert client.get("/api/metrics", headers=PIN).status_code == 200


@pytest.mark.parametrize("utterance,intent", [
    ("Ramesh Gupta ka hisaab dikhao", "balance_query"),
    ("Ramesh customer ko 2 kilo cheeni", "credit_sale"),
    ("aaj ka hisaab kya hai", "summary_query"),
    ("undo karo", "undo"),
    ("haan theek hai", "confirm"),
    ("nahi rehne do", "cancel"),
])
def test_commands_do_not_swallow_ledger_speech(client, db, utterance, intent):
    customers, items = catalogs(db)
    assert voice_pipeline.parse_utterance(utterance, customers, items).intent == intent


# ---------------------------------------------------------------- Improvement Phase 2: stock, offers, reset

from urllib.parse import unquote


def item(client, name):
    return next(i for i in client.get("/api/items").json() if i["name"] == name)


def stock_of(client, name):
    return item(client, name)["stock_milli"]


def commit_utterance(client, text, **extra):
    draft = process(client, text)
    assert draft["status"] == "ready", draft
    saved = commit_key(client, draft["idempotency_key"], **extra)
    assert saved.status_code == 200, saved.text
    return saved.json()


def patch_item(client, name, **body):
    return client.patch(f"/api/items/{item(client, name)['id']}", json=body)


# ---- seed & migration

def test_seed_demonstrates_tracked_low_and_untracked_items(client, db):
    items = {i["name"]: i for i in client.get("/api/items").json()}
    assert {n: i["stock_milli"] for n, i in items.items()} == {
        "Cheeni": 25_000, "Atta": None, "Toor Dal": None, "Milk": 4_000, "Sunflower Oil": None, "Rice": 15_000}
    assert all(i["low_stock_threshold_milli"] == 5_000 for i in items.values())
    assert [n for n, i in items.items() if i["is_low_stock"]] == ["Milk"]
    with db() as conn:  # backdated seed sales never consumed the opening stock
        assert conn.execute("SELECT COUNT(*) FROM ledger_entries WHERE stock_deducted_milli IS NOT NULL").fetchone()[0] == 0


def test_previous_build_database_gains_stock_columns_without_changes(tmp_path, monkeypatch):
    """A database from the cash-sale build upgrades with every item untracked."""
    from app import config, database, limits

    monkeypatch.setattr(config, "DATABASE_PATH", str(tmp_path / "prev.db"))
    monkeypatch.setattr(limits, "BCRYPT_ROUNDS", 4)
    database.initialize_db()
    new_columns = {"items": ("stock_milli", "low_stock_threshold_milli", "stock_epoch"),
                   "ledger_entries": ("stock_deducted_milli", "stock_epoch")}
    with database.connect() as conn:  # roll the schema back to the previous build's shape
        for table, columns in new_columns.items():
            for column in columns:
                conn.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
        history = conn.execute("SELECT id, group_id, amount_paise FROM ledger_entries ORDER BY id").fetchall()
        rates = conn.execute("SELECT id, unit_price_paise FROM items ORDER BY id").fetchall()

    database.initialize_db()
    database.initialize_db()  # idempotent

    with database.connect() as conn:
        assert [tuple(r) for r in conn.execute("SELECT id, group_id, amount_paise FROM ledger_entries ORDER BY id")] \
            == [tuple(r) for r in history]
        assert [tuple(r) for r in conn.execute("SELECT id, unit_price_paise FROM items ORDER BY id")] \
            == [tuple(r) for r in rates]
        rows = conn.execute("SELECT stock_milli, low_stock_threshold_milli, stock_epoch FROM items").fetchall()
        assert {tuple(r) for r in rows} == {(None, 5_000, 0)}
        assert ledger_store.balance_mismatches(conn, 1) == []


# ---- automatic deduction & undo restore

@pytest.mark.parametrize("utterance", ["Karthik ko 2 kilo cheeni likh do", "Cash mein 2 kilo cheeni biki"])
def test_sale_deducts_on_commit_not_preview_and_undo_restores(client, db, utterance):
    draft = process(client, utterance)
    assert stock_of(client, "Cheeni") == 25_000  # preview changes nothing
    group = commit_key(client, draft["idempotency_key"]).json()["group_id"]
    assert stock_of(client, "Cheeni") == 23_000
    assert commit_key(client, draft["idempotency_key"]).json()["replayed"] is True
    assert stock_of(client, "Cheeni") == 23_000  # replay never deducts twice
    assert client.post(f"/api/ledger/undo/{group}").status_code == 200
    assert stock_of(client, "Cheeni") == 25_000
    assert client.post(f"/api/ledger/undo/{group}").status_code == 409
    assert stock_of(client, "Cheeni") == 25_000  # and never restores twice
    assert_ledger_consistent(db)


def test_multi_line_sale_deducts_each_tracked_item_atomically(client):
    saved = commit_utterance(client, "Karthik ko 2 kilo cheeni aur 1 litre milk aur 3 kilo atta")
    assert (stock_of(client, "Cheeni"), stock_of(client, "Milk"), stock_of(client, "Atta")) == (23_000, 3_000, None)
    client.post(f"/api/ledger/undo/{saved['group_id']}")
    assert (stock_of(client, "Cheeni"), stock_of(client, "Milk"), stock_of(client, "Atta")) == (25_000, 4_000, None)


def test_payments_and_amount_only_sales_leave_stock_alone(client):
    commit_utterance(client, "Ramesh Gupta ne 100 rupaye diye")
    commit_utterance(client, "Cash sale 150")
    saved = commit_utterance(client, "Karthik ko 50 rupaye ki cheeni")  # no weight was said
    assert saved["entries"][0]["quantity_milli"] is None
    assert (stock_of(client, "Cheeni"), stock_of(client, "Milk"), stock_of(client, "Rice")) == (25_000, 4_000, 15_000)


def test_stock_clamps_at_zero_and_undo_returns_only_what_was_taken(client):
    saved = commit_utterance(client, "Cash mein 10 litre milk biki")  # only 4 L on the shelf
    assert saved["entries"][0]["amount_paise"] == 60_000  # the sale itself is recorded in full
    assert stock_of(client, "Milk") == 0
    client.post(f"/api/ledger/undo/{saved['group_id']}")
    assert stock_of(client, "Milk") == 4_000  # not 10


def test_sale_from_empty_shelf_stays_zero(client):
    patch_item(client, "Milk", stock_milli=0)
    saved = commit_utterance(client, "Cash mein 2 litre milk biki")
    assert stock_of(client, "Milk") == 0
    client.post(f"/api/ledger/undo/{saved['group_id']}")
    assert stock_of(client, "Milk") == 0


def test_untracked_items_stay_null_through_sale_and_undo(client, db):
    saved = commit_utterance(client, "Karthik ko 3 kilo atta likh do")
    assert stock_of(client, "Atta") is None
    client.post(f"/api/ledger/undo/{saved['group_id']}")
    assert stock_of(client, "Atta") is None
    oil = process(client, "Priya Nair ko 1 litre sunflower oil")
    client.post("/api/voice/resolve", json={"idempotency_key": oil["idempotency_key"], "amounts": {"0": 22_000}})
    assert commit_key(client, oil["idempotency_key"]).status_code == 200
    assert stock_of(client, "Sunflower Oil") is None


def test_enabling_tracking_between_sale_and_undo_does_not_invent_stock(client):
    saved = commit_utterance(client, "Karthik ko 3 kilo atta likh do")
    patch_item(client, "Atta", stock_milli=30_000)
    client.post(f"/api/ledger/undo/{saved['group_id']}")
    assert stock_of(client, "Atta") == 30_000


@pytest.mark.parametrize("change,expected", [
    ({"stock_milli": 50_000}, 50_000),     # recounted: the new count is the truth
    ({"stock_milli": None}, None),         # tracking switched off
    ({"add_stock_milli": 10_000}, 35_000),  # new delivery: the sale is still given back
])
def test_undo_respects_stock_changes_made_after_the_sale(client, change, expected):
    saved = commit_utterance(client, "Karthik ko 2 kilo cheeni likh do")
    assert patch_item(client, "Cheeni", **change).status_code == 200
    assert client.post(f"/api/ledger/undo/{saved['group_id']}").status_code == 200
    assert stock_of(client, "Cheeni") == expected


# ---- manual stock API

def test_patch_item_stock_toggle_add_and_low_badge(client):
    assert patch_item(client, "Atta", stock_milli=0).json()["is_low_stock"] is True
    added = patch_item(client, "Atta", add_stock_milli=12_500).json()
    assert (added["stock_milli"], added["is_tracked"], added["is_low_stock"]) == (12_500, True, False)
    assert patch_item(client, "Atta", low_stock_threshold_milli=12_500).json()["is_low_stock"] is True
    off = patch_item(client, "Atta", stock_milli=None).json()
    assert (off["stock_milli"], off["is_tracked"], off["is_low_stock"]) == (None, False, False)
    # "+ Stock" on an untracked item turns tracking on.
    assert patch_item(client, "Atta", add_stock_milli=2_000).json()["stock_milli"] == 2_000
    # Editing rates leaves stock alone.
    assert patch_item(client, "Cheeni", unit_price_paise=4_600).json()["stock_milli"] == 25_000


@pytest.mark.parametrize("body", [
    {"stock_milli": -1}, {"add_stock_milli": 0}, {"add_stock_milli": -5}, {"add_stock_milli": None},
    {"add_stock_milli": 1, "stock_milli": 1}, {"low_stock_threshold_milli": None},
    {"stock_milli": 100_000_001}, {"add_stock_milli": 100_000_000}, {"stock_epoch": 9},
])
def test_patch_item_rejects_bad_stock_values(client, body):
    assert patch_item(client, "Cheeni", **body).status_code == 422
    assert stock_of(client, "Cheeni") == 25_000


# ---- voice stock commands

@pytest.mark.parametrize("utterance,expected", [
    ("20 kilo cheeni stock mein add karo", {"Cheeni": 45_000}),
    ("Add 10 litre milk stock", {"Milk": 14_000}),
    ("Atta ka stock 30 kilo set karo", {"Atta": 30_000}),
    ("चीनी का स्टॉक 40 किलो सेट करो", {"Cheeni": 40_000}),
    ("oil ka stock 5 add karo", {"Sunflower Oil": 5_000}),
    ("500 gram cheeni stock mein jodo", {"Cheeni": 25_500}),
    ("20 kilo cheeni aur 10 litre milk stock mein add karo", {"Cheeni": 45_000, "Milk": 14_000}),
    ("20 kilo cheeni stock mein add karo, nahi, 30 kilo", {"Cheeni": 55_000}),
    ("basmati chawal stock 10 kilo add karo", {"Rice": 25_000}),
])
def test_voice_add_and_set_stock(client, db, utterance, expected):
    with db() as conn:
        drafts = conn.execute("SELECT COUNT(*) FROM pending_entries").fetchone()[0]
    entries = ledger_count(db)
    result = process(client, utterance)
    assert result["intent"] in ("stock_add", "stock_set") and result["status"] == "answer", result
    assert {n: stock_of(client, n) for n in expected} == expected
    assert {u["name"]: u["after_milli"] for u in result["stock_updates"]} == expected
    assert ledger_count(db) == entries  # stock speech never writes the khata
    with db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM pending_entries").fetchone()[0] == drafts


def test_voice_stock_answer_reads_back_old_and_new_counts(client):
    assert process(client, "20 kilo cheeni stock mein add karo")["answer"] == "Cheeni ka stock 25 kg se 45 kg ho gaya."
    assert process(client, "Atta ka stock 30 kilo set karo")["answer"] == "Atta ka stock 30 kg (tracking shuru)."


def test_voice_stop_tracking(client):
    result = process(client, "Cheeni ka stock tracking band karo")
    assert (result["intent"], result["status"]) == ("stock_untrack", "answer")
    assert stock_of(client, "Cheeni") is None
    commit_utterance(client, "Cash mein 2 kilo cheeni biki")
    assert stock_of(client, "Cheeni") is None


@pytest.mark.parametrize("utterance", [
    "cheeni stock 20 kilo", "cheeni ka stock add karo", "stock add karo 20 kilo",
    "add 20 kilo cheeni set stock", "2000 kilo cheeni stock add karo", "20 kilo cheeni aur 5 stock add karo",
])
def test_unclear_stock_speech_changes_nothing(client, db, utterance):
    before, entries = client.get("/api/items").json(), ledger_count(db)
    result = process(client, utterance)
    assert result["intent"] == "stock_unclear", result
    assert result["idempotency_key"] is None
    assert client.get("/api/items").json() == before and ledger_count(db) == entries


def test_low_confidence_stock_command_changes_nothing(client):
    assert process(client, "Atta ka stock 30 kilo set karo", confidence=0.4)["status"] == "retry"
    assert stock_of(client, "Atta") is None


@pytest.mark.parametrize("utterance", [
    "Kya khatam hone wala hai?", "Low stock items dikhao", "kam stock dikhao", "क्या खत्म होने वाला है",
])
def test_voice_low_stock_query(client, utterance):
    result = process(client, utterance)
    assert (result["intent"], result["status"]) == ("low_stock_query", "answer")
    assert result["answer"] == "Kam stock: Milk 4 litre. Mangwa lijiye."
    assert [i["name"] for i in result["low_stock"]] == ["Milk"]


def test_low_stock_query_follows_sales_and_handles_no_tracking(client):
    commit_utterance(client, "Cash mein 11 kilo rice biki")
    assert {i["name"] for i in process(client, "kya khatam hone wala hai")["low_stock"]} == {"Milk", "Rice"}
    for name in ("Cheeni", "Milk", "Rice"):
        patch_item(client, name, stock_milli=None)
    assert process(client, "kya khatam hone wala hai")["answer"] == "Abhi kisi item ka stock track nahi ho raha."


def test_stock_speech_is_spoken_in_english(client):
    client.patch("/api/settings/voice", json={"preferred_language": "en-IN"})
    assert process(client, "Add 10 litre milk stock")["speech_text"] == "Milk stock changed from 4 litre to 14 litre."


@pytest.mark.parametrize("utterance,intent", [
    ("Koi restock suggestion?", "summary_query"),
    ("Ramesh Gupta ko 2 kilo cheeni stock se likh do", "credit_sale"),
    ("Ramesh Gupta ko 10 rupaye discount", "credit_sale"),
    ("Ramesh Gupta ne 500 offer wale jama kiye", "payment_received"),
    ("sabko reminder bhejo", "send_reminder"),
    ("Cash mein 2 kilo cheeni biki", "cash_sale"),
])
def test_stock_and_offer_words_do_not_swallow_other_speech(client, db, utterance, intent):
    customers, items = catalogs(db)
    assert voice_pipeline.parse_utterance(utterance, customers, items).intent == intent


# ---- offer broadcast

def offer_links_for(client, **body):
    response = client.post("/api/customers/offer-links", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def test_offer_links_cover_active_customers_with_phones_only(client, db):
    result = offer_links_for(client, template="festival", occasion="Diwali", discount_percent=10)
    names = {r["name"] for r in result["recipients"]}
    assert len(result["recipients"]) == 11 and "Ramesh Yadav" not in names
    assert result["skipped_no_phone"] == 1 and result["mock_mode"] is True
    assert all(r["is_test_number"] for r in result["recipients"])
    for r in result["recipients"]:
        assert re.fullmatch(r"https://wa\.me/\d+\?text=[^ &#]+", r["wa_link"])
        assert r["wa_link"].startswith(f"https://wa.me/{r['phone']}?text=")
        message = unquote(r["wa_link"].split("?text=")[1])
        assert message == r["message"]
        assert r["name"] in message and "Diwali" in message and "10% discount" in message
        assert "Lakshmi Kirana & General Store" in message and "baaki" not in message  # never leaks dues

    sunita = customer_by_name(client, "Sunita Sharma")
    client.delete(f"/api/customers/{sunita['id']}?confirm=true", headers=PIN)
    after = offer_links_for(client, template="weekend")
    assert len(after["recipients"]) == 10 and after["skipped_no_phone"] == 1
    assert not any("Deleted" in r["name"] for r in after["recipients"])


@pytest.mark.parametrize("body,expected,absent", [
    ({"template": "festival"}, ["Tyohaar ki shubhkamnayein", "khaas offer"], "%"),
    ({"template": "weekend", "discount_percent": 15}, ["Is weekend", "15% discount"], "Tyohaar"),
    ({"template": "new_stock", "item_name": "Basmati Chawal"}, ["Basmati Chawal aa gaya hai"], "%"),
    ({"template": "new_stock"}, ["naya saman aa gaya hai"], "%"),
    ({"template": "festival", "occasion": "Holi", "language": "en-IN"}, ["Hello", "Happy Holi", "a special offer"], "%"),
])
def test_offer_templates_never_invent_details(client, body, expected, absent):
    message = offer_links_for(client, **body)["recipients"][0]["message"]
    for bit in expected:
        assert bit in message
    assert absent not in message


def test_offer_text_is_encoded_and_flattened(client):
    result = offer_links_for(client, template="new_stock", item_name="Dal & Rice #1\nCall now?x=1")
    first = result["recipients"][0]
    assert "\n" not in first["message"]
    query = first["wa_link"].split("?text=")[1]
    assert "&" not in query and "#" not in query and " " not in query


@pytest.mark.parametrize("body", [
    {}, {"template": "spam"}, {"template": "festival", "discount_percent": 0},
    {"template": "festival", "discount_percent": 91}, {"template": "festival", "occasion": "x" * 41},
    {"template": "festival", "message": "custom"}, {"template": "festival", "language": "fr-FR"},
])
def test_offer_links_validation(client, body):
    assert client.post("/api/customers/offer-links", json=body).status_code == 422


def test_real_phone_numbers_are_not_labelled_test_numbers(client):
    client.post("/api/customers", json={"name": "Real Person", "phone": "9876501234"})
    flags = {r["name"]: r["is_test_number"] for r in offer_links_for(client, template="weekend")["recipients"]}
    assert flags["Real Person"] is False and flags["Ramesh Gupta"] is True


@pytest.mark.parametrize("utterance,offer", [
    ("Diwali 10% discount offer sabko bhejo",
     {"template": "festival", "occasion": "Diwali", "discount_percent": 10, "item_name": None}),
    ("Naya basmati chawal aaya hai offer banao",
     {"template": "new_stock", "occasion": None, "discount_percent": None, "item_name": "Basmati Chawal"}),
    ("weekend discount 15 percent sabko bhejo",
     {"template": "weekend", "occasion": None, "discount_percent": 15, "item_name": None}),
    ("दिवाली ऑफर सबको भेजो",
     {"template": "festival", "occasion": "Diwali", "discount_percent": None, "item_name": None}),
])
def test_voice_broadcast_offer_prepares_but_sends_nothing(client, db, utterance, offer):
    entries = ledger_count(db)
    result = process(client, utterance)
    assert (result["intent"], result["status"]) == ("broadcast_offer", "action"), result
    assert {k: result["offer"][k] for k in offer} == offer
    assert result["idempotency_key"] is None and ledger_count(db) == entries
    # The returned parameters are accepted as-is by the link endpoint.
    assert offer_links_for(client, **result["offer"])["recipients"]


# ---- PIN-gated fresh shop reset

def table_counts(db):
    with db() as conn:
        return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in (
            "shops", "items", "customers", "ledger_entries", "pending_entries", "daily_summaries", "item_stats")}


def test_reset_requires_the_pin_and_changes_nothing_without_it(client, db):
    before = table_counts(db)
    assert client.post("/api/settings/reset-demo").status_code == 401
    assert client.post("/api/settings/reset-demo", headers=WRONG_PIN).status_code == 401
    assert table_counts(db) == before


def test_reset_is_covered_by_the_pin_lockout(client, db):
    before = table_counts(db)
    codes = [client.post("/api/settings/reset-demo", headers=WRONG_PIN).status_code for _ in range(5)]
    assert codes == [401, 401, 401, 401, 429]
    assert client.post("/api/settings/reset-demo", headers=PIN).status_code == 429
    assert table_counts(db) == before


def test_reset_empties_the_shop_and_it_stays_empty_after_restart(client, db):
    from app import database

    commit_utterance(client, "Cash mein 2 kilo cheeni biki")
    process(client, "Mahesh ko 1 kilo cheeni likh do")  # a pending draft holding a name
    undone = commit_utterance(client, "Karthik ko 1 kilo atta likh do")
    client.post(f"/api/ledger/undo/{undone['group_id']}")  # self-referencing reversal rows
    rates = [(i["name"], i["unit_price_paise"], i["cost_price_paise"]) for i in client.get("/api/items").json()]

    result = client.post("/api/settings/reset-demo", headers=PIN)
    assert result.status_code == 200
    assert result.json()["removed"]["customers"] == 12

    database.initialize_db()  # restart must not re-seed
    counts = table_counts(db)
    assert counts == {"shops": 1, "items": 6, "customers": 0, "ledger_entries": 0, "pending_entries": 0,
                      "daily_summaries": 0, "item_stats": 0}
    with db() as conn:
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    items = client.get("/api/items").json()
    assert [(i["name"], i["unit_price_paise"], i["cost_price_paise"]) for i in items] == rates
    assert all(i["stock_milli"] is None for i in items)
    settings = client.get("/api/settings").json()
    assert settings["upi_id"] is None and settings["shop_name"] == "Lakshmi Kirana & General Store"
    stats = summary(client)
    assert stats["total_outstanding_paise"] == 0 and stats["last_30_days"]["total_sales_paise"] == 0
    assert stats["top_items"] == [] and stats["top_overdue_customers"] == []
    assert client.get("/api/customers").json() == [] and client.get("/api/ledger").json() == []


def test_empty_shop_works_for_a_new_shopkeeper(client, db):
    client.post("/api/settings/reset-demo", headers=PIN)
    assert process(client, "aaj ka hisaab kya hai")["status"] == "answer"
    assert offer_links_for(client, template="weekend")["recipients"] == []
    draft = process(client, "Mahesh ko 1 kilo cheeni likh do")
    assert draft["status"] == "new_customer"
    client.post("/api/voice/resolve", json={"idempotency_key": draft["idempotency_key"], "create_customer": True})
    assert commit_key(client, draft["idempotency_key"]).status_code == 200
    assert_ledger_consistent(db)


def test_reset_is_not_reachable_by_voice(client, db):
    before = table_counts(db)
    for phrase in ("reset demo", "fresh shop reset karo", "sab data delete karo"):
        process(client, phrase)
    after = table_counts(db)
    assert {k: v for k, v in after.items() if k != "pending_entries"} == \
        {k: v for k, v in before.items() if k != "pending_entries"}


# ---------------------------------------------------------------- shop profile

NEW_PROFILE = {"shop_name": "Sharma General Store", "owner_name": "Meena Sharma"}


def profile(client):
    settings = client.get("/api/settings").json()
    return settings["shop_name"], settings["owner_name"]


def test_profile_update_requires_the_pin(client):
    original = profile(client)
    assert client.put("/api/settings/profile", json=NEW_PROFILE).status_code == 401
    assert client.put("/api/settings/profile", json=NEW_PROFILE, headers=WRONG_PIN).status_code == 401
    assert profile(client) == original


def test_new_shop_can_set_its_name_after_reset(client):
    from app import database

    assert client.post("/api/settings/reset-demo", headers=PIN).status_code == 200
    saved = client.put("/api/settings/profile", json=NEW_PROFILE, headers=PIN)
    assert saved.status_code == 200 and saved.json() == NEW_PROFILE
    database.initialize_db()  # a restart keeps the new names
    assert profile(client) == ("Sharma General Store", "Meena Sharma")

    client.post("/api/customers", json={"name": "Asha", "phone": "9000012345"})
    offer = offer_links_for(client, template="weekend")["recipients"][0]["message"]
    draft = process(client, "Asha ko 500 rupaye udhaar")
    commit_key(client, draft["idempotency_key"])
    asha = customer_by_name(client, "Asha")
    reminder = client.get(f"/api/customers/{asha['id']}/reminder").json()["message"]
    for message in (offer, reminder):
        assert "Sharma General Store" in message and "Lakshmi Kirana" not in message


def test_profile_names_are_flattened_to_one_line(client):
    body = {"shop_name": "  Sharma\nGeneral\tStore  ", "owner_name": "मीना शर्मा"}
    assert client.put("/api/settings/profile", json=body, headers=PIN).status_code == 200
    assert profile(client) == ("Sharma General Store", "मीना शर्मा")


@pytest.mark.parametrize("body", [
    {}, {"shop_name": "Only Shop"}, {"shop_name": "   ", "owner_name": "A"},
    {"shop_name": "A", "owner_name": "\u0007"}, {"shop_name": "x" * 61, "owner_name": "A"},
    {**NEW_PROFILE, "pin_hash": "x"},
])
def test_profile_validation(client, body):
    original = profile(client)
    assert client.put("/api/settings/profile", json=body, headers=PIN).status_code == 422
    assert profile(client) == original


# ---------------------------------------------------------------- neural demo voices, presets, item offers

import asyncio
import base64

VOICE_TABLE = [
    ("en-IN", "female", "en-IN-NeerjaNeural"), ("en-IN", "male", "en-IN-PrabhatNeural"),
    ("hi-IN", "female", "hi-IN-SwaraNeural"), ("hi-IN", "male", "hi-IN-MadhurNeural"),
    ("ta-IN", "female", "ta-IN-PallaviNeural"), ("ta-IN", "male", "ta-IN-ValluvarNeural"),
]
FAKE_MP3 = b"\xff\xf3\x64\xc4fake-mp3"
BROWSER_FALLBACK = {"fallback": "browser", "audio_base64": None, "content_type": None}


@pytest.fixture
def neural(monkeypatch):
    """A working fake edge-tts that records what it was asked to say."""
    from app import neural_tts

    calls = []

    async def fake(text, voice):
        calls.append((text, voice))
        return FAKE_MP3

    monkeypatch.setattr(neural_tts, "_fetch_mp3", fake)
    return calls


def speak_request(client, **body):
    response = client.post("/api/voice/speak", json={"text": "Namaste", **body})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("language,gender,voice", VOICE_TABLE)
def test_mock_mode_uses_the_mapped_indian_neural_voice(client, neural, language, gender, voice):
    result = speak_request(client, language=language, voice_gender=gender)
    assert result == {"fallback": None, "audio_base64": base64.b64encode(FAKE_MP3).decode(),
                      "content_type": "audio/mpeg"}
    assert neural == [("Namaste", voice)]


def test_neural_voice_defaults_to_the_saved_gender(client, neural):
    client.patch("/api/settings/voice", json={"voice_gender": "male"})
    speak_request(client, language="hi-IN")
    assert neural[-1][1] == "hi-IN-MadhurNeural"


def test_blank_sarvam_key_uses_neural_voice_even_when_mock_is_off(client, neural, monkeypatch):
    from app import config

    monkeypatch.setattr(config, "MOCK_MODE", False)
    assert speak_request(client)["content_type"] == "audio/mpeg"
    assert len(neural) == 1


NEURAL_REPLY = {"fallback": None, "audio_base64": base64.b64encode(FAKE_MP3).decode(), "content_type": "audio/mpeg"}


@pytest.mark.parametrize("failure", ["http_503", "timeout", "network", "no_audio"])
def test_live_sarvam_speech_failure_answers_with_the_neural_voice(client, live, neural, monkeypatch, caplog, failure):
    from app import limits

    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(limits, "TTS_TIMEOUT_SECONDS", 0.3)

    def handler(request):
        if failure == "http_503":
            return httpx.Response(503, json={"error": {"code": "service_unavailable", "message": "Namaste busy"}})
        if failure == "timeout":
            time.sleep(1.0)
        if failure == "network":
            raise httpx.ConnectError("boom", request=request)
        return httpx.Response(200, json={"audios": []})

    live["handler"] = handler
    started = time.perf_counter()
    assert speak_request(client) == NEURAL_REPLY
    assert time.perf_counter() - started < 1.0  # no waiting for the slow upstream
    assert neural == [("Namaste", "hi-IN-SwaraNeural")]
    if failure == "http_503":  # status, reason and code are logged, never the message
        assert "HTTP 503 Service Unavailable, code service_unavailable" in caplog.text
        assert "busy" not in caplog.text
    assert_no_leaks(caplog, FAKE_KEY)


def test_live_sarvam_failure_with_neural_disabled_uses_the_browser(client, live, neural, monkeypatch):
    from app import config

    monkeypatch.setattr(config, "NEURAL_TTS_ENABLED", False)
    live["handler"] = lambda request: httpx.Response(503)
    assert speak_request(client) == BROWSER_FALLBACK
    assert neural == []


def test_slow_speech_to_text_cannot_hold_up_speech(client, live, neural, monkeypatch):
    """Abandoned STT / LLM calls keep their threads; replies must not queue behind them."""
    from app import voice_pipeline

    assert voice_pipeline._TTS_EXECUTOR is not voice_pipeline._EXECUTOR
    busy = threading.Event()
    blockers = [voice_pipeline._EXECUTOR.submit(busy.wait, 5) for _ in range(voice_pipeline._EXECUTOR._max_workers)]
    try:
        live["handler"] = lambda request: httpx.Response(200, json={"audios": ["UklGRg=="]})
        assert speak_request(client)["audio_base64"] == "UklGRg=="
    finally:
        busy.set()
        for blocker in blockers:
            blocker.result()


@pytest.mark.parametrize("failure", ["offline", "library_error", "empty_audio"])
def test_neural_failure_falls_back_to_the_browser(client, monkeypatch, caplog, failure):
    from app import neural_tts

    secret_text = "Ramesh Gupta ka 1315 rupaye baaki hai"

    async def broken(text, _voice):
        if failure == "offline":
            raise OSError(f"no route while sending {text}")
        if failure == "library_error":
            raise RuntimeError(f"service rejected {text}")
        return b""

    monkeypatch.setattr(neural_tts, "_fetch_mp3", broken)
    caplog.set_level(logging.DEBUG)
    assert speak_request(client, text=secret_text) == BROWSER_FALLBACK
    assert "neural voice" in caplog.text
    assert secret_text not in caplog.text  # even when the library error quotes it


def test_neural_timeout_is_capped(client, monkeypatch):
    from app import limits, neural_tts

    assert limits.NEURAL_TTS_TIMEOUT_SECONDS == 6.0
    monkeypatch.setattr(limits, "NEURAL_TTS_TIMEOUT_SECONDS", 0.2)

    async def slow(_text, _voice):
        await asyncio.sleep(2)
        return FAKE_MP3

    monkeypatch.setattr(neural_tts, "_fetch_mp3", slow)
    started = time.perf_counter()
    assert speak_request(client) == BROWSER_FALLBACK
    assert time.perf_counter() - started < 1.0


def test_timeout_also_covers_a_blocking_network_call(client, monkeypatch):
    """asyncio's timeout cannot interrupt blocking code such as a hanging DNS lookup."""
    from app import limits, neural_tts

    monkeypatch.setattr(limits, "NEURAL_TTS_TIMEOUT_SECONDS", 0.2)

    async def blocking(_text, _voice):
        time.sleep(1.0)
        return FAKE_MP3

    monkeypatch.setattr(neural_tts, "_fetch_mp3", blocking)
    started = time.perf_counter()
    assert speak_request(client) == BROWSER_FALLBACK
    assert time.perf_counter() - started < 0.8


def scripted_voice(monkeypatch, outcomes):
    from app import neural_tts

    attempts = []

    async def scripted(_text, _voice):
        attempts.append(1)
        if not outcomes.pop(0):
            raise OSError("offline")
        return FAKE_MP3

    monkeypatch.setattr(neural_tts, "_fetch_mp3", scripted)
    return attempts


def test_one_slow_or_failed_prompt_does_not_disable_the_next(client, monkeypatch):
    attempts = scripted_voice(monkeypatch, [False, True, False, True])
    results = [speak_request(client, text=f"Prompt {n}")["fallback"] for n in range(4)]  # uncached
    assert results == ["browser", None, "browser", None]  # failures are not consecutive
    assert len(attempts) == 4


def test_after_two_failures_the_browser_voice_is_used_at_once_then_neural_retries(client, monkeypatch):
    from app import neural_tts

    attempts = scripted_voice(monkeypatch, [False, False, True])
    assert speak_request(client) == BROWSER_FALLBACK
    assert speak_request(client) == BROWSER_FALLBACK
    assert speak_request(client) == BROWSER_FALLBACK  # cooling down: no further wait
    assert len(attempts) == 2
    real_clock = neural_tts.time.monotonic
    monkeypatch.setattr(neural_tts.time, "monotonic", lambda: real_clock() + 31)
    assert speak_request(client)["content_type"] == "audio/mpeg"


def test_only_speech_uses_the_neural_service(client, neural):
    result = process(client, "Karthik ko 1 kilo atta likh do")
    commit_key(client, result["idempotency_key"])
    assert neural == []


def test_disabled_neural_tts_sends_nothing_and_uses_the_browser(client, neural, monkeypatch):
    from app import config, neural_tts

    monkeypatch.setattr(config, "NEURAL_TTS_ENABLED", False)
    for language, gender, _voice in VOICE_TABLE:
        assert speak_request(client, text="Ramesh Gupta ka baaki", language=language,
                             voice_gender=gender) == BROWSER_FALLBACK
    assert neural == []
    assert neural_tts.synthesize("Namaste", "hi-IN", "female") is None  # enforced below the route too
    assert neural == []


def test_disabling_neural_tts_does_not_affect_live_sarvam(client, live, monkeypatch):
    from app import config

    monkeypatch.setattr(config, "NEURAL_TTS_ENABLED", False)
    live["handler"] = lambda request: httpx.Response(200, json={"audios": ["UklGRg=="]})
    assert speak_request(client)["audio_base64"] == "UklGRg=="


@pytest.mark.parametrize("value,expected", [
    (None, True), ("true", True), ("TRUE", True), ("1", True),
    ("false", False), ("0", False), ("off", False), ("", False), ("flase", False),
])
def test_neural_tts_setting_is_read_from_the_environment(value, expected):
    import os
    import subprocess
    import sys
    from pathlib import Path

    env = {k: v for k, v in os.environ.items() if k != "NEURAL_TTS_ENABLED"}
    if value is not None:
        env["NEURAL_TTS_ENABLED"] = value
    # A fresh interpreter, ignoring any local .env, so only `value` is in play.
    code = ("import dotenv; dotenv.load_dotenv = lambda *a, **k: False; "
            "from app import config; print(config.NEURAL_TTS_ENABLED)")
    backend = Path(__file__).resolve().parents[1] / "backend"
    output = subprocess.run([sys.executable, "-c", code], cwd=backend, env=env, capture_output=True,
                            text=True, check=True).stdout.strip()
    assert output == str(expected)


def test_neural_tts_defaults_are_shipped_in_env_example_and_compose():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    assert re.search(r"^NEURAL_TTS_ENABLED=true$", (root / ".env.example").read_text(encoding="utf-8"), re.M)
    assert "NEURAL_TTS_ENABLED: ${NEURAL_TTS_ENABLED:-true}" in (
        root / "docker-compose.yml").read_text(encoding="utf-8")


def test_edge_tts_is_pinned_and_importable():
    from pathlib import Path

    import edge_tts

    requirements = (Path(__file__).resolve().parents[1] / "backend" / "requirements.txt").read_text()
    assert f"edge-tts=={edge_tts.__version__}" in requirements


# ---- the 12 demo presets

EXPECTED_PRESETS = [
    ("Udhaar", "Ramesh Gupta ka 20 rupaye udhaar likho", "credit_sale", "ready"),
    ("Udhaar", "Karthik ko 2 kilo cheeni udhaar do", "credit_sale", "ready"),
    ("Udhaar", "Ramesh Gupta ko 2 kilo cheeni, nahi, 5 kilo kar do", "credit_sale", "ready"),
    ("Udhaar", "Ramesh ko 100 rupaye udhaar", "credit_sale", "disambiguate"),
    ("Udhaar", "Suresh ko 2 kilo cheeni udhaar do", "credit_sale", "new_customer"),
    ("Cash & Jama", "Cash mein 3 litre doodh bika", "cash_sale", "ready"),
    ("Cash & Jama", "Ramesh Gupta ne 500 jama kiye", "payment_received", "ready"),
    ("Cash & Jama", "Ramesh Gupta ne 5000 jama kiye", "payment_received", "ready"),
    ("Stock", "20 kilo cheeni stock mein add karo", "stock_add", "answer"),
    ("Stock", "Kya khatam hone wala hai?", "low_stock_query", "answer"),
    ("Offers & Reminders", "Cheeni par 10% discount offer sabko bhejo", "broadcast_offer", "action"),
    ("Offers & Reminders", "Ramesh Gupta ko reminder bhejo", "send_reminder", "answer"),
    ("Q&A", "Aaj ka hisaab kya hai?", "summary_query", "answer"),
]


def test_thirteen_categorised_presets_in_order(client):
    presets = client.get("/api/voice/presets").json()
    assert [(p["category"], p["text"]) for p in presets] == [(c, t) for c, t, _, _ in EXPECTED_PRESETS]
    assert len({p["id"] for p in presets}) == 13
    assert all(p["label"] and p["confidence"] >= 0.65 for p in presets)


@pytest.mark.parametrize("category,text,intent,status", EXPECTED_PRESETS)
def test_each_preset_reaches_its_feature(client, category, text, intent, status):
    result = process(client, text, confidence=0.94)
    assert (result["intent"], result["status"]) == (intent, status), result


@pytest.mark.parametrize("preset_id,customer,amount", [
    ("simple_udhaar", "Ramesh Gupta", 2_000),
    ("item_udhaar", "Karthik Raman", 9_000),
    ("correction", "Ramesh Gupta", 22_500),
])
def test_direct_udhaar_presets_commit_for_the_right_customer(client, db, preset_id, customer, amount):
    preset = next(p for p in client.get("/api/voice/presets").json() if p["id"] == preset_id)
    before = customer_by_name(client, customer)["balance_paise"]
    saved = commit_utterance(client, preset["text"])
    assert saved["customer"]["name"] == customer
    assert [e["amount_paise"] for e in saved["entries"]] == [amount]  # one line: 2 kg was replaced, not added
    assert saved["balance_paise"] == before + amount
    if preset_id == "correction":
        assert saved["entries"][0]["quantity_milli"] == 5_000
    assert_ledger_consistent(db)


def test_correction_without_a_customer_shows_what_was_understood_and_saves_nothing(client, db):
    before = ledger_count(db)
    result = process(client, "2 kilo cheeni, nahi, 5 kilo kar do")
    assert result["prompt"].startswith("5 kg Cheeni ₹225 udhaar samajh gaya. Kis customer ka khata hai?")
    assert result["lines"][0]["quantity_milli"] == 5_000
    assert commit_key(client, result["idempotency_key"]).status_code == 409
    assert ledger_count(db) == before


def test_advance_preset_warns_with_the_exact_amount(client):
    result = process(client, "Ramesh Gupta ne 5000 jama kiye")
    assert result["advance_warning"] == "Advance balance ₹3,685 banega — Confirm karein?"


# ---- item-specific discount offers

@pytest.mark.parametrize("utterance,template,item_name,discount_text,message_bit", [
    ("Cheeni par 10% discount offer sabko bhejo", "item", "Cheeni", "10%", "Cheeni par 10% discount chal raha hai"),
    ("Atta par 5 rupaye off offer banao", "item", "Atta", "₹5 off", "Atta par ₹5 off chal raha hai"),
    ("आटा पर 5 रुपये छूट ऑफर सबको भेजो", "item", "Atta", "₹5 off", "Atta par ₹5 off"),
    ("Ghee par 15 percent off offer sabko bhejo", "item", "Ghee", "15%", "Ghee par 15% discount"),
    ("Diwali mein toor dal par 10% offer sabko bhejo", "festival", "Toor Dal", "10%",
     "Diwali ki shubhkamnayein! Lakshmi Kirana & General Store mein Toor Dal par 10% discount"),
    ("Weekend par rice par 20 rupaye off offer sabko bhejo", "weekend", "Rice", "₹20 off", "Rice par ₹20 off hai"),
    ("cheeni aur atta par 5% discount offer sabko bhejo", "item", "Cheeni aur Atta", "5%",
     "Cheeni aur Atta par 5% discount"),
])
def test_voice_item_offers_highlight_item_and_discount(client, utterance, template, item_name, discount_text,
                                                       message_bit):
    result = process(client, utterance)
    assert result["intent"] == "broadcast_offer", result
    offer = result["offer"]
    assert (offer["template"], offer["item_name"], offer["discount_text"]) == (template, item_name, discount_text)
    message = offer_links_for(client, **offer)["recipients"][0]["message"]
    assert message_bit in message
    if template == "item":
        assert "shubhkamnayein" not in message and "Tyohaar" not in message  # no invented festival


@pytest.mark.parametrize("body,expected", [
    ({"template": "item", "item_name": "Cheeni", "discount_text": "10%"}, "Cheeni par 10% discount chal raha hai"),
    ({"template": "item", "item_name": "Atta", "discount_text": "₹5 off"}, "Atta par ₹5 off"),
    ({"template": "item", "item_name": "Atta"}, "Atta par khaas offer"),
    ({"template": "item", "discount_text": "Buy 2 get 1 free"}, "mein Buy 2 get 1 free chal raha hai"),
    ({"template": "festival", "occasion": "Holi", "item_name": "Milk", "discount_text": "5% off"},
     "Milk par 5% discount"),
    ({"template": "weekend", "item_name": "Rice", "discount_text": "₹10 off"}, "Is weekend"),
    ({"template": "new_stock", "item_name": "Basmati Chawal", "discount_text": "10%"},
     "Basmati Chawal aa gaya hai. Saath mein 10% discount."),
    ({"template": "item", "item_name": "Cheeni", "discount_text": "10%", "language": "en-IN"},
     "has 10% off on Cheeni."),
    ({"template": "item", "item_name": "Cheeni", "discount_text": "12%", "discount_percent": 30},
     "12% discount"),
])
def test_offer_links_with_item_and_discount_text(client, body, expected):
    result = offer_links_for(client, **body)
    first = result["recipients"][0]
    assert expected in first["message"]
    assert unquote(first["wa_link"].split("?text=")[1]) == first["message"]
    assert "30%" not in first["message"]
    assert "₹45" not in first["message"]  # shelf prices are never added


@pytest.mark.parametrize("body", [
    {"template": "item"}, {"template": "item", "item_name": "   "},
    {"template": "item", "item_name": "Atta", "discount_text": "5"},
    {"template": "festival", "discount_text": "7.5"},
    {"template": "item", "discount_text": "x" * 41},
])
def test_offer_discount_validation(client, body):
    assert client.post("/api/customers/offer-links", json=body).status_code == 422


@pytest.mark.parametrize("utterance", [
    "Ramesh Gupta ko cheeni par 5 rupaye off offer bhejo", "Ramesh Gupta ko 10 rupaye discount",
])
def test_single_customer_discount_speech_is_not_a_broadcast(client, db, utterance):
    customers, items = catalogs(db)
    assert voice_pipeline.parse_utterance(utterance, customers, items).intent != "broadcast_offer"


# ---------------------------------------------------------------- live API daily cap


def set_limit(monkeypatch, value):
    from app import config

    monkeypatch.setattr(config, "LIVE_API_DAILY_LIMIT", value)


def usage_rows(db):
    with db() as conn:
        return [tuple(r) for r in conn.execute("SELECT day, calls, limit_warned FROM api_usage ORDER BY day")]


def sarvam_ok(request):
    """A mock Sarvam that answers every endpoint successfully."""
    if request.url.path == "/speech-to-text":
        return httpx.Response(200, json={"transcript": "Ramesh Gupta ka kitna baaki hai"})
    if request.url.path == "/text-to-speech":
        return httpx.Response(200, json={"audios": ["UklGRg=="]})
    if is_router(json.loads(request.content)):
        return route_reply(intent="business_qa")
    return chat_reply(json.dumps({"answer": "Live jawab."}))


def audio_request(client):
    return client.post("/api/voice/process-audio", files={"file": ("v.wav", _wav(), "audio/wav")},
                       data={"language": "hi-IN"}).json()


def cap_warnings(caplog):
    return [r for r in caplog.records if "LIVE_API_DAILY_LIMIT" in r.getMessage()]


def test_daily_cap_falls_back_cleanly_for_every_kind_of_call(client, live, neural, monkeypatch, db, caplog):
    caplog.set_level(logging.DEBUG)
    set_limit(monkeypatch, 3)
    live["handler"] = sarvam_ok

    # Within the cap: routing, phrasing and speech all really go upstream.
    assert process(client, "Aaj ka hisaab kya hai?")["answer"] == "Live jawab."
    assert speak_request(client)["audio_base64"] == "UklGRg=="
    assert len(live["requests"]) == 3

    # Cap reached: every path still works, and nothing else is sent upstream.
    summary_answer = process(client, "Aaj ka hisaab kya hai?")
    assert summary_answer["status"] == "answer"
    assert summary_answer["answer"].startswith("Aaj ₹0 ka udhaar likha gaya")  # SQL template

    spoken = speak_request(client, text="Ramesh Gupta ka baaki")
    assert spoken["content_type"] == "audio/mpeg"  # edge-tts takes over
    assert neural == [("Ramesh Gupta ka baaki", "hi-IN-SwaraNeural")]

    parsed = process(client, "Karthik ko 1 kilo atta likh do")
    assert parsed["status"] == "ready"  # deterministic parser, and saving still works
    assert commit_key(client, parsed["idempotency_key"]).status_code == 200
    assert process(client, "arre woh wale bhai aaye the")["intent"] == "unknown"  # no LLM rewrite

    heard = audio_request(client)
    assert (heard["status"], heard["fallback"], heard["live_limit_reached"]) == ("retry", "text", True)
    assert "limit poori ho gayi" in heard["prompt"]

    assert len(live["requests"]) == 3
    assert usage_rows(db)[0][1] == 3  # blocked attempts are not counted

    # The app is told to listen with the browser instead of uploading audio.
    health = client.get("/api/health").json()
    assert health == {"status": "ok", "voice_mode": "demo", "mock_mode": False, "live_limit_reached": True}
    assert client.get("/api/voice/capabilities").json()["voice_mode"] == "demo"

    # Exactly one warning, with no key, transcript or spoken text.
    warnings = cap_warnings(caplog)
    assert len(warnings) == 1 and warnings[0].levelno == logging.WARNING
    assert_no_leaks(caplog, FAKE_KEY, "Ramesh Gupta ka baaki", "Karthik ko 1 kilo", "arre woh")


def test_health_is_unchanged_while_under_the_cap(client, live):
    assert client.get("/api/health").json() == {"status": "ok", "voice_mode": "live", "mock_mode": False}


def test_cap_survives_a_restart_and_warns_only_once(client, live, neural, monkeypatch, db, caplog):
    from app import database

    caplog.set_level(logging.DEBUG)
    set_limit(monkeypatch, 1)
    live["handler"] = sarvam_ok
    speak_request(client)
    database.initialize_db()  # restart
    for _ in range(3):
        assert speak_request(client)["content_type"] == "audio/mpeg"
    assert len(live["requests"]) == 1
    assert usage_rows(db)[0][1:] == (1, 1)
    assert len(cap_warnings(caplog)) == 1


def test_cap_resets_at_midnight_ist_not_utc(client, live, neural, monkeypatch, db):
    from datetime import datetime, timezone

    set_limit(monkeypatch, 1)
    live["handler"] = sarvam_ok
    clock = {"now": datetime(2026, 3, 10, 18, 20, tzinfo=timezone.utc)}  # 23:50 IST on the 10th
    monkeypatch.setattr(timeutil, "now_utc", lambda: clock["now"])
    assert speak_request(client, text="Pehla")["content_type"] == "audio/wav"
    assert speak_request(client, text="Doosra")["content_type"] == "audio/mpeg"
    clock["now"] = datetime(2026, 3, 10, 18, 40, tzinfo=timezone.utc)  # 00:10 IST on the 11th
    assert speak_request(client, text="Teesra")["content_type"] == "audio/wav"
    assert [row[0] for row in usage_rows(db)] == ["2026-03-10", "2026-03-11"]


def test_failed_upstream_calls_count_toward_the_cap(client, live, neural, monkeypatch, db):
    set_limit(monkeypatch, 5)
    live["handler"] = lambda request: httpx.Response(503)
    assert speak_request(client)["content_type"] == "audio/mpeg"  # the neural voice answers instead
    assert len(neural) == 1
    assert usage_rows(db)[0][1] == 1


def test_zero_means_unlimited(client, live, monkeypatch, db, caplog):
    caplog.set_level(logging.DEBUG)
    set_limit(monkeypatch, 0)
    live["handler"] = sarvam_ok
    for n in range(6):
        assert speak_request(client, text=f"Jawab {n}")["content_type"] == "audio/wav"  # uncached sentences
    assert len(live["requests"]) == 6 and usage_rows(db)[0][1] == 6
    assert cap_warnings(caplog) == []
    assert "live_limit_reached" not in client.get("/api/health").json()


# ---- reply audio: memory cache and inline audio on /process

def test_a_repeated_live_prompt_comes_from_the_cache(client, live, monkeypatch, db):
    set_limit(monkeypatch, 0)
    live["handler"] = sarvam_ok
    first = speak_request(client, text="Likh diya")
    again = speak_request(client, text="Likh diya")
    assert first == again and first["content_type"] == "audio/wav"
    assert len(live["requests"]) == 1 and usage_rows(db)[0][1] == 1  # no upstream call, no cap request


def test_demo_neural_audio_is_cached_per_language_and_gender(client, neural):
    for _ in range(3):
        speak_request(client, text="Haan ya nahi boliye", language="hi-IN", voice_gender="female")
    speak_request(client, text="Haan ya nahi boliye", language="hi-IN", voice_gender="male")
    speak_request(client, text="Haan ya nahi boliye", language="en-IN", voice_gender="female")
    assert [voice for _text, voice in neural] == ["hi-IN-SwaraNeural", "hi-IN-MadhurNeural", "en-IN-NeerjaNeural"]


def test_failed_speech_is_not_cached(client, monkeypatch):
    attempts = scripted_voice(monkeypatch, [False, True])
    assert speak_request(client, text="Undo kar diya") == BROWSER_FALLBACK
    assert speak_request(client, text="Undo kar diya")["content_type"] == "audio/mpeg"
    assert len(attempts) == 2


def test_the_cache_keeps_the_128_most_recent_clips(client, neural):
    from app import reply_audio

    assert reply_audio.MAX_ENTRIES == 128
    for n in range(129):
        speak_request(client, text=f"Clip {n}")
    assert len(reply_audio._cache) == 128
    speak_request(client, text="Clip 128")  # newest: cached
    speak_request(client, text="Clip 0")  # oldest: evicted, so synthesized again
    assert len(neural) == 130


def test_reset_and_customer_deletion_empty_the_cache(client, neural):
    speak_request(client, text="Ramesh Gupta ka ₹1,315 baaki hai.")
    client.delete("/api/customers/1?confirm=true", headers=PIN)
    speak_request(client, text="Ramesh Gupta ka ₹1,315 baaki hai.")
    assert client.post("/api/settings/reset-demo", headers=PIN).status_code == 200
    speak_request(client, text="Ramesh Gupta ka ₹1,315 baaki hai.")
    assert len(neural) == 3


def test_process_with_speak_returns_the_reply_audio_inline(client, neural):
    response = client.post("/api/voice/process", json={"text": "Ramesh Gupta ka kitna baaki hai", "speak": True})
    result = response.json()
    assert result["audio_mime"] == "audio/mpeg" and result["audio_base64"] == base64.b64encode(FAKE_MP3).decode()
    assert neural == [(result["speech_text"], "hi-IN-SwaraNeural")]
    # The app's own /speak for the same sentence (e.g. a replay) is a cache hit.
    speak_request(client, text=result["speech_text"], language=result["reply_language"])
    assert len(neural) == 1


def test_process_without_speak_is_unchanged(client, neural):
    result = client.post("/api/voice/process", json={"text": "Ramesh Gupta ka kitna baaki hai"}).json()
    assert "audio_base64" not in result and "audio_mime" not in result
    assert neural == []


@pytest.mark.parametrize("text", ["Naya customer jodo", "Suresh ko 2 kilo cheeni udhaar do"])
def test_no_inline_audio_for_sentences_the_app_does_not_read(client, neural, text):
    result = client.post("/api/voice/process", json={"text": text, "speak": True}).json()
    assert (result["audio_base64"], result["audio_mime"]) == (None, None)
    assert neural == []


def test_slow_inline_audio_does_not_hold_up_the_reply(client, monkeypatch):
    from app import limits, neural_tts

    calls = []

    async def slow(text, _voice):
        calls.append(text)
        await asyncio.sleep(0.8)
        return FAKE_MP3

    monkeypatch.setattr(neural_tts, "_fetch_mp3", slow)
    monkeypatch.setattr(limits, "INLINE_TTS_WAIT_SECONDS", 0.2)
    started = time.perf_counter()
    result = client.post("/api/voice/process", json={"text": "Ramesh Gupta ka kitna baaki hai", "speak": True}).json()
    assert time.perf_counter() - started < 0.7
    assert result["audio_base64"] is None
    # The app now asks /speak: it joins the synthesis already running instead of starting another.
    assert speak_request(client, text=result["speech_text"])["content_type"] == "audio/mpeg"
    assert len(calls) == 1


def test_process_audio_with_speak_returns_sarvam_audio_inline(client, live):
    def handler(request):
        if request.url.path == "/speech-to-text":
            return httpx.Response(200, json={"transcript": "Ramesh Gupta ka kitna baaki hai"})
        return httpx.Response(200, json={"audios": ["UklGRg=="]})

    live["handler"] = handler
    result = client.post("/api/voice/process-audio", files={"file": ("v.wav", _wav(), "audio/wav")},
                         data={"language": "hi-IN", "speak": "true"}).json()
    assert (result["audio_base64"], result["audio_mime"]) == ("UklGRg==", "audio/wav")
    paths = [r.url.path for r in live["requests"]]  # a balance question also gets routed in between
    assert (paths[0], paths[-1], paths.count("/text-to-speech")) == ("/speech-to-text", "/text-to-speech", 1)


def test_concurrent_calls_cannot_exceed_the_cap(client, monkeypatch, db):
    from concurrent.futures import ThreadPoolExecutor

    from app import api_usage

    set_limit(monkeypatch, 10)
    with ThreadPoolExecutor(max_workers=16) as pool:
        granted = list(pool.map(lambda _: api_usage.reserve(), range(60)))
    assert granted.count(True) == 10
    assert usage_rows(db)[0][1] == 10


def test_openai_llm_calls_share_the_cap(client, live, monkeypatch):
    from app import config

    monkeypatch.setattr(config, "LLM_PROVIDER", "openai")
    monkeypatch.setattr(config, "OPENAI_API_KEY", "sk-openai-fake")
    set_limit(monkeypatch, 2)  # one command: routing plus phrasing

    def handler(request):
        assert request.headers["Authorization"] == "Bearer sk-openai-fake"
        return sarvam_ok(request)

    live["handler"] = handler
    assert process(client, "Aaj ka hisaab kya hai?")["answer"] == "Live jawab."
    assert process(client, "Aaj ka hisaab kya hai?")["answer"].startswith("Aaj ₹0")
    assert [r.url.host for r in live["requests"]] == ["api.openai.com"] * 2


def test_demo_mode_never_uses_the_allowance(client, neural, monkeypatch, db):
    set_limit(monkeypatch, 1)
    process(client, "Aaj ka hisaab kya hai?")
    speak_request(client)
    assert audio_request(client).get("live_limit_reached") is None
    assert usage_rows(db) == []


def test_capped_speech_respects_the_neural_off_switch(client, live, neural, monkeypatch):
    from app import config

    set_limit(monkeypatch, 1)
    monkeypatch.setattr(config, "NEURAL_TTS_ENABLED", False)
    live["handler"] = sarvam_ok
    speak_request(client)
    assert speak_request(client) == BROWSER_FALLBACK
    assert neural == []


def test_fresh_shop_reset_does_not_reset_the_cap(client, live, neural, monkeypatch, db):
    set_limit(monkeypatch, 1)
    live["handler"] = sarvam_ok
    speak_request(client)
    assert client.post("/api/settings/reset-demo", headers=PIN).status_code == 200
    assert speak_request(client)["content_type"] == "audio/mpeg"
    assert usage_rows(db)[0][1] == 1


def test_blocked_audio_message_is_spoken_in_english(client, live, neural, monkeypatch):
    set_limit(monkeypatch, 1)
    live["handler"] = sarvam_ok
    speak_request(client)
    client.patch("/api/settings/voice", json={"preferred_language": "en-IN"})
    assert audio_request(client)["speech_text"] == "Today's live voice limit is reached. Tap the mic again, or type."


@pytest.mark.parametrize("value,expected", [
    (None, 150), ("150", 150), (" 20 ", 20), ("0", 0), ("", 150), ("-5", 150), ("abc", 150), ("1.5", 150),
])
def test_daily_limit_is_read_from_the_environment(value, expected):
    from app import config

    assert config._as_limit(value, 150) == expected


def test_daily_limit_defaults_are_shipped():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    assert re.search(r"^LIVE_API_DAILY_LIMIT=150$", (root / ".env.example").read_text(encoding="utf-8"), re.M)
    assert "LIVE_API_DAILY_LIMIT: ${LIVE_API_DAILY_LIMIT:-150}" in (
        root / "docker-compose.yml").read_text(encoding="utf-8")
    assert '_as_limit(os.getenv("LIVE_API_DAILY_LIMIT"), 150)' in (
        root / "backend" / "app" / "config.py").read_text(encoding="utf-8")


# ---------------------------------------------------------------- screen language, routing priority, source

NAVIGATION = [("Analytics dikhao", "analytics"), ("Settings kholo", "settings"),
              ("Customers dikhao", "customers"), ("Home jao", "home"), ("zara Analytics dikha do", "analytics")]
SCREEN_LANGUAGE = [
    ("Screen Hindi mein karo", "hi"), ("Display language English karo", "en"), ("App Tamil mein dikhao", "ta"),
    ("Screen Hinglish karo", "hinglish"), ("Change screen language to English", "en"),
    ("स्क्रीन हिंदी में करो", "hi"), ("ஆப் தமிழ் காட்டு", "ta"),
]


def pending_count(db):
    with db() as conn:
        return conn.execute("SELECT COUNT(*) FROM pending_entries").fetchone()[0]


def voice_pair(client):
    settings = client.get("/api/settings").json()
    return settings["voice_gender"], settings["preferred_language"]


@pytest.mark.parametrize("text,language", SCREEN_LANGUAGE)
def test_change_ui_language_by_voice_never_touches_voice_settings(client, db, text, language):
    client.patch("/api/settings/voice", json={"preferred_language": "en-IN", "voice_gender": "male"})
    result = process(client, text)
    assert (result["status"], result["intent"], result["ui_language"]) == ("action", "change_ui_language", language)
    assert result["source"] == "deterministic" and result["settings_update"] is None
    # Confirmed in the language just chosen, in the chosen speaker voice.
    reply_language = {"hinglish": "hi-IN", "en": "en-IN", "hi": "hi-IN", "ta": "ta-IN"}[language]
    assert (result["reply_language"], result["voice_gender"]) == (reply_language, "male")
    assert result["speech_text"] == result["prompt"] != ""
    assert voice_pair(client) == ("male", "en-IN")
    assert pending_count(db) == 0


@pytest.mark.parametrize("text", ["Switch to Hindi", "Speak in English", "Hindi mein bolo"])
def test_voice_language_commands_are_not_screen_language_commands(client, text):
    result = process(client, text)
    assert (result["intent"], result["ui_language"]) == ("set_voice", None)


@pytest.mark.parametrize("text,tab", NAVIGATION)
def test_navigation_is_never_a_new_customer(client, db, text, tab):
    result = process(client, text)
    assert (result["intent"], result["navigate_to"], result["new_customer_name"]) == ("navigate", tab, None)
    assert pending_count(db) == 0


@pytest.mark.parametrize("text,intent", [(t, "navigate") for t, _ in NAVIGATION]
                         + [(t, "change_ui_language") for t, _ in SCREEN_LANGUAGE])
def test_app_commands_beat_the_live_llm_and_are_not_sent_to_it(client, live, text, intent):
    live["handler"] = lambda request: route_reply(intent="add_customer", customer_name="Analytics")
    result = process(client, text)
    assert (result["intent"], result["source"]) == (intent, "deterministic")
    assert live["requests"] == []


@pytest.mark.parametrize("name", ["Analytics", "Settings", "Screen", "Home", "App"])
def test_llm_cannot_turn_an_app_word_into_a_customer(client, live, name):
    live["handler"] = lambda request: route_reply(intent="add_customer", customer_name=name)
    result = process(client, f"mujhe {name} wala kuch chahiye tha bhai")
    assert result["new_customer_name"] is None


@pytest.mark.parametrize("text", ["Naya customer jodo", "Add new customer", "Customer add karo", "नया ग्राहक जोड़ो"])
def test_add_customer_command_only_opens_the_form(client, db, text):
    before = len(client.get("/api/customers").json())
    result = process(client, text)
    assert (result["status"], result["intent"], result["new_customer_name"]) == ("action", "add_customer", None)
    english = text == "Add new customer" or text == "Customer add karo" and result["reply_language"] == "en-IN"
    assert result["reply_language"] == ("en-IN" if english else "hi-IN")
    assert result["speech_text"] == ("Say the customer's name." if english else "Customer ka naam boliye")
    assert len(client.get("/api/customers").json()) == before and pending_count(db) == 0


def test_llm_add_customer_keeps_only_a_name_that_was_heard(client, live):
    live["handler"] = lambda request: route_reply(intent="add_customer", customer_name="mahesh")
    assert process(client, "Mahesh bhai ko apni list mein daalna hai")["new_customer_name"] == "Mahesh"
    live["handler"] = lambda request: route_reply(intent="add_customer", customer_name="Vikram")
    assert process(client, "Mahesh bhai ko apni list mein daalna hai")["new_customer_name"] is None


def test_source_says_who_decided(client, live, monkeypatch):
    live["handler"] = lambda request: route_reply(intent="navigate", tab="analytics")
    rescued = process(client, "arre woh graph wali cheez saamne lao")
    assert (rescued["source"], rescued["navigate_to"]) == ("sarvam-105b", "analytics")

    live["requests"].clear()
    complete = process(client, "Ramesh Gupta ka 20 rupaye udhaar likho")  # fast path: no LLM call
    assert (complete["source"], complete["totals"]["credit_sale_paise"]) == ("deterministic", 2_000)
    assert live["requests"] == []

    live["handler"] = lambda request: httpx.Response(500)
    assert process(client, "Aaj ka hisaab kya hai?")["source"] == "deterministic"


@pytest.mark.parametrize("text,intent", [
    ("Ramesh Gupta ka 20 rupaye udhaar likho", "credit_sale"),
    ("Ramesh Gupta ne 500 jama kiye", "payment_received"),
    ("Cash mein 3 litre doodh bika", "cash_sale"),
    ("Ramesh Gupta ko 2 kilo cheeni, nahi, 5 kilo kar do", "credit_sale"),
    ("Analytics dikhao", "navigate"),
    ("Screen English mein karo", "change_ui_language"),
])
def test_complete_commands_take_the_fast_path_without_the_llm(client, live, text, intent):
    live["handler"] = lambda request: pytest.fail("a complete command must not wait for the LLM")
    result = process(client, text)
    assert (result["intent"], result["source"]) == (intent, "deterministic")
    assert live["requests"] == []


def test_complete_stock_change_takes_the_fast_path(client, live):
    live["handler"] = lambda request: pytest.fail("a stock change must not wait for the LLM")
    result = process(client, "20 kilo cheeni stock mein add karo")
    assert (result["intent"], result["source"]) == ("stock_add", "deterministic")
    assert live["requests"] == []


def test_llm_router_asks_for_a_short_reply_without_reasoning(client, live):
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return route_reply(intent="unknown")

    live["handler"] = handler
    process(client, "arre woh graph wali cheez saamne lao")
    assert (seen[0]["max_tokens"], seen[0]["reasoning_effort"]) == (180, None)


def test_source_in_demo_mode_and_parse_alias(client):
    response = client.post("/api/voice/parse", json={"text": "Analytics dikhao"})
    assert response.status_code == 200
    assert (response.json()["source"], response.json()["navigate_to"]) == ("deterministic", "analytics")
    assert process(client, "Ramesh Gupta ka 20 rupaye udhaar likho")["source"] == "deterministic"


@pytest.mark.parametrize("amount", [999_999, 5_000, 50])
def test_llm_cannot_change_a_spoken_amount(client, live, amount):
    live["handler"] = lambda request: route_reply(intent="record_udhaar", command=f"Ramesh Gupta {amount} rupaye udhaar")
    result = process(client, "Ramesh Gupta ka 20 rupaye udhaar likho")
    assert result["totals"]["credit_sale_paise"] == 2_000


@pytest.mark.parametrize("intent,command", [
    ("record_payment", "Ramesh Gupta 500 rupaye jama"),
    ("record_udhaar", "Ramesh Gupta ko 2 kilo cheeni udhaar"),
    ("record_cash", "cash sale 150"),
])
def test_llm_cannot_invent_money(client, live, db, intent, command):
    live["handler"] = lambda request: route_reply(intent=intent, command=command)
    result = process(client, "arre woh wale bhai aaye the")
    assert (result["intent"], result["source"], result["lines"]) == ("unknown", "deterministic", [])
    assert pending_count(db) == 0


def test_a_spoken_number_may_not_be_used_twice(client):
    from app import intent_router

    items = [{"id": 1, "name": "Cheeni", "aliases": "cheeni"}]
    once = [{"quantity_milli": 2_000, "amount_paise": None}]
    assert intent_router._numbers_were_spoken(once, "2 kilo cheeni", items)
    assert not intent_router._numbers_were_spoken(once + [{"quantity_milli": None, "amount_paise": 200}],
                                                  "2 kilo cheeni", items)
    half = [{"quantity_milli": 500, "amount_paise": None}]
    assert intent_router._numbers_were_spoken(half, "paanch sau gram cheeni", items)
    assert not intent_router._numbers_were_spoken(half, "cheeni likh do", items)


def test_llm_cannot_pick_between_two_customers_with_the_same_name(client, live):
    live["handler"] = lambda request: route_reply(intent="record_udhaar", command="Ramesh Gupta 100 rupaye udhaar")
    result = process(client, "Ramesh ko 100 rupaye udhaar")
    assert result["status"] == "disambiguate" and len(result["options"]) == 2


@pytest.mark.parametrize("command", ["20 kilo cheeni stock mein add karo", "cheeni ka stock 500 kilo set karo"])
def test_llm_cannot_change_stock(client, live, command):
    before = client.get("/api/items").json()
    live["handler"] = lambda request: route_reply(intent="stock_update", command=command)
    result = process(client, "arre woh godown wala kaam kar dena")
    assert (result["intent"], result["stock_updates"]) == ("stock_unclear", [])
    assert client.get("/api/items").json() == before


@pytest.mark.parametrize("intent", ["undo", "confirm", "export_csv", "pin_change_blocked", "delete_all", ""])
def test_llm_cannot_trigger_actions_outside_its_list(client, live, intent):
    live["handler"] = lambda request: route_reply(intent=intent, command="undo")
    result = process(client, "arre woh wale bhai aaye the")
    assert (result["intent"], result["undo_group_id"], result["export_csv"]) == ("unknown", None, False)


@pytest.mark.parametrize("reply", ['[1, 2]', '"navigate"', '{"intent": 7}', '{"intent":"navigate","tab":"admin"}',
                                   '{"intent":"change_ui_language","ui_language":"fr"}'])
def test_malformed_router_replies_fall_back(client, live, reply):
    live["handler"] = lambda request: chat_reply(reply)
    result = process(client, "arre woh wale bhai aaye the")
    assert (result["intent"], result["source"]) == ("unknown", "deterministic")


@pytest.mark.parametrize("text", ["PIN 4321 kar do", "mera pin kya hai", "पिन बदलो"])
def test_pin_speech_never_reaches_the_llm(client, live, text):
    live["handler"] = lambda request: pytest.fail("PIN speech must not reach the LLM")
    process(client, text)
    assert live["requests"] == []


def test_live_tts_waits_longer_than_other_calls(client, live, monkeypatch):
    from app import limits

    assert (limits.TTS_TIMEOUT_SECONDS, limits.UPSTREAM_TIMEOUT_SECONDS) == (4.0, 7.0)
    monkeypatch.setattr(limits, "UPSTREAM_TIMEOUT_SECONDS", 0.2)
    monkeypatch.setattr(limits, "TTS_TIMEOUT_SECONDS", 1.5)

    def slow(request):
        time.sleep(0.6)
        return httpx.Response(200, json={"audios": ["UklGRg=="]})

    live["handler"] = slow
    assert speak_request(client)["audio_base64"] == "UklGRg=="


def test_the_app_waits_longer_for_speech_than_the_server_does():
    from pathlib import Path

    from app import limits

    source = (Path(__file__).resolve().parents[1] / "frontend" / "src" / "voice.js").read_text(encoding="utf-8")
    fetch_limit = re.search(r"FETCH_LIMIT_MS = (\d+)", source)
    assert fetch_limit is not None
    wait_ms = int(fetch_limit.group(1))
    # Sarvam's limit, then the neural fallback's, plus time for the round trip.
    assert wait_ms >= (limits.TTS_TIMEOUT_SECONDS + limits.NEURAL_TTS_TIMEOUT_SECONDS) * 1000 + 1000


def test_only_the_central_helper_uses_browser_speech():
    from pathlib import Path

    src = Path(__file__).resolve().parents[1] / "frontend" / "src"
    users = {p.name for p in src.rglob("*.js*") if "speechSynthesis" in p.read_text(encoding="utf-8")}
    assert users == {"voice.js"}


def test_live_stt_sends_a_bare_audio_type(client, live):
    live["handler"] = lambda request: httpx.Response(200, json={"transcript": "Home dikhao"})
    client.post("/api/voice/process-audio", files={"file": ("v.webm", b"x" * 100, "audio/webm;codecs=opus")},
                data={"language": "hi-IN", "duration_ms": "1000"})
    form = live["requests"][0].read()
    assert b"Content-Type: audio/webm\r\n" in form and b"codecs" not in form


@pytest.mark.parametrize("example", ["रमेश को 2 किलो चीनी", "ரமேஷ்க்கு 2 கிலோ சர்க்கரை"])
def test_native_script_placeholder_examples_really_work(client, example):
    result = process(client, example)
    assert result["intent"] == "credit_sale" and result["lines"][0]["quantity_milli"] == 2_000


def choose(client, text, ids):
    response = client.post("/api/voice/choose", json={"text": text, "customer_ids": ids})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("said,expected", [
    ("Gupta", "Ramesh Gupta"), ("Ramesh Yadav wala", "Ramesh Yadav"), ("B-12", "Ramesh Gupta"),
    ("doodh wale", "Ramesh Yadav"), ("दूसरा नहीं, यादव", None), ("यादव", "Ramesh Yadav"), ("गुप्ता", "Ramesh Gupta"),
    ("Ramesh", None), ("Gupta nahi", None), ("Gupta ya Yadav", None), ("Sunita", None), ("haan", None),
])
def test_spoken_customer_choice(client, db, said, expected):
    options = process(client, "Ramesh ko 100 rupaye udhaar")["options"]
    names = {o["id"]: o["label"] for o in options}
    before = pending_count(db)
    result = choose(client, said, [o["id"] for o in options])
    if expected is None:
        assert result["decision"] != "chosen"
    else:
        assert result["decision"] == "chosen" and names[result["customer_id"]].startswith(expected)
    assert pending_count(db) == before


def test_spoken_choice_by_position_and_cancel(client):
    ids = [o["id"] for o in process(client, "Ramesh ko 100 rupaye udhaar")["options"]]
    assert choose(client, "doosra wala", ids) == {"decision": "chosen", "customer_id": ids[1]}
    assert choose(client, "pehla", ids) == {"decision": "chosen", "customer_id": ids[0]}
    assert choose(client, "cancel karo", ids) == {"decision": "cancel", "customer_id": None}
    assert choose(client, "pehla", [999_999]) == {"decision": "unclear", "customer_id": None}
    assert client.post("/api/voice/choose", json={"text": "x", "customer_ids": []}).status_code == 422


# ---------------------------------------------------------------- cross-script names, yes / no, English replies

from app import phonetic  # noqa: E402


@pytest.mark.parametrize("spoken", ["कार्तिक", "Kartik", "Karthik", "karthick", "கார்த்திக்"])
def test_name_spellings_share_one_phonetic_key(spoken):
    assert phonetic.same_name(spoken, "Karthik")


def test_transliteration_of_devanagari_and_tamil():
    assert phonetic.transliterate("कार्तिक रमन") == "kaartik raman"
    assert [phonetic.key(w) for w in "कार्तिक रमन".split()] == ["kartik", "raman"]
    assert phonetic.key("கார்த்திக்") == "kartik"
    assert phonetic.key("Bhavna") == "bavna" and phonetic.key("Phool") == "ful"


@pytest.mark.parametrize("a,b", [("Ramesh", "Rakesh"), ("Mahesh", "Ramesh"), ("Kaur", "kar"), ("Raju", "Ravi")])
def test_different_names_never_match(a, b):
    assert not phonetic.same_name(a, b)


def test_devanagari_speech_finds_a_latin_customer(client):
    karthik = customer_by_name(client, "Karthik Raman")
    result = process(client, "कार्तिक रमन को 100 रुपये उधार")
    assert result["status"] == "ready"
    assert result["customer"]["id"] == karthik["id"]
    assert result["lines"][0]["amount_paise"] == 10_000


@pytest.mark.parametrize("utterance", ["कार्तिक को 50 रुपये उधार", "Kartik ko 50 rupaye likh do",
                                       "Karthik ko 50 rupaye likh do"])
def test_first_name_in_any_spelling_finds_the_customer(client, utterance):
    result = process(client, utterance)
    assert result["status"] == "ready" and result["customer"]["name"] == "Karthik Raman"


def test_similar_but_different_name_is_still_a_new_customer(client):
    result = process(client, "Rakesh ko 50 rupaye likh do")
    assert result["status"] == "new_customer" and result["new_customer_name"] == "Rakesh"


def test_devanagari_new_customer_is_found_again_in_any_script(client):
    first = process(client, "महेश कुमार को 50 रुपये उधार")
    assert first["status"] == "new_customer" and first["new_customer_name"] == "महेश कुमार"
    ready = client.post("/api/voice/resolve", json={
        "idempotency_key": first["idempotency_key"], "create_customer": True}).json()
    commit = client.post("/api/ledger/commit", json={"idempotency_key": ready["idempotency_key"]})
    assert commit.status_code == 200, commit.text

    for later in ("महेश कुमार का कितना बाकी है", "Mahesh Kumar ka kitna baaki hai", "Mahesh ka kitna baaki hai"):
        answer = process(client, later)
        assert answer["status"] == "answer", later
        assert answer["customer"]["name"] == "महेश कुमार", later
        assert answer["customer"]["balance_paise"] == 5_000, later


@pytest.mark.parametrize("language,hint", [
    ("en-IN", "Say yes or no."),
    ("hi-IN", "Haan ya nahi boliye."),
    ("ta-IN", "ஆம் அல்லது இல்லை சொல்லுங்கள்."),
])
def test_confirmation_prompt_follows_the_voice_language(client, language, hint):
    client.patch("/api/settings/voice", json={"preferred_language": language})
    result = process(client, "Karthik ko 1 kilo atta likh do")
    assert result["status"] == "ready" and result["reply_language"] == language
    assert result["speech_text"].endswith(hint)
    assert result["prompt"].endswith("Confirm karein?")  # on-screen text is unchanged


def test_confirmation_prompt_switches_when_the_voice_language_changes(client):
    hints = []
    for language in ("hi-IN", "en-IN", "ta-IN"):
        client.patch("/api/settings/voice", json={"preferred_language": language})
        hints.append(process(client, "Karthik ko 1 kilo atta likh do")["speech_text"].split("? ")[-1]
                     if language == "hi-IN" else
                     process(client, "Karthik ko 1 kilo atta likh do")["speech_text"].split("confirm. ")[-1])
    assert hints == ["Haan ya nahi boliye.", "Say yes or no.", "ஆம் அல்லது இல்லை சொல்லுங்கள்."]


def test_only_ready_drafts_get_the_yes_no_hint(client):
    assert "Haan ya nahi" not in process(client, "Ramesh Gupta ka kitna baaki hai")["speech_text"]
    assert "Haan ya nahi" not in process(client, "Mahesh ko dedh kilo atta likh do")["speech_text"]


@pytest.mark.parametrize("said", ["yes", "confirm", "ok", "haan", "ji", "aam", "ஆம்", "haan ji"])
def test_every_mode_accepts_these_yes_words(client, said):
    for language in ("en-IN", "hi-IN", "ta-IN"):
        client.patch("/api/settings/voice", json={"preferred_language": language})
        assert voice_pipeline.confirm_reply(said) == "confirm", (said, language)
        response = client.post("/api/voice/confirm-reply", json={"text": said})
        assert response.status_code == 200 and response.json()["decision"] == "confirm", (said, language)


@pytest.mark.parametrize("said", ["nahi ji", "ji nahi", "no"])
def test_ji_never_turns_a_no_into_yes(said):
    assert voice_pipeline.confirm_reply(said) == "cancel"


@pytest.mark.parametrize("utterance", [
    "Add 100 rupees credit to Ramesh Gupta",
    "Add 2 kilo cheeni to Karthik",
    "Show analytics",
    "Open settings",
    "What is the balance of Ramesh Gupta",
    "How much does Karthik owe",
    "Ramesh Gupta paid 500",
])
def test_auto_mode_replies_in_english_to_english_commands(client, utterance):
    result = process(client, utterance)
    assert result["reply_language"] == "en-IN", result.get("speech_text")


@pytest.mark.parametrize("utterance", [
    "Ramesh Gupta ka balance kitna hai",
    "Karthik ko 100 rupaye credit likho",
    "Analytics dikhao",
    "Karthik se 200 payment jama",
])
def test_auto_mode_keeps_hinglish_replies_when_hindi_grammar_is_heard(client, utterance):
    assert process(client, utterance)["reply_language"] == "hi-IN"


def test_auto_mode_lets_sarvam_detect_and_uses_its_english(client, live):
    live["handler"] = lambda request: (
        httpx.Response(200, json={"transcript": "Karthik 2 kilo cheeni", "language_code": "en-IN"})
        if request.url.path == "/speech-to-text" else httpx.Response(200, json={"audios": ["UklGRg=="]}))
    result = client.post("/api/voice/process-audio", files={"file": ("v.wav", _wav(), "audio/wav")},
                         data={"language": "hi-IN"}).json()
    assert b"unknown" in live["requests"][0].read()
    assert result["reply_language"] == "en-IN"
    assert result["speech_text"].endswith("Say yes or no.")


def test_explicit_voice_language_is_sent_to_sarvam_and_wins(client, live):
    client.patch("/api/settings/voice", json={"preferred_language": "hi-IN"})
    live["handler"] = lambda request: httpx.Response(
        200, json={"transcript": "Karthik 2 kilo cheeni", "language_code": "en-IN"})
    result = client.post("/api/voice/process-audio", files={"file": ("v.wav", _wav(), "audio/wav")},
                         data={"language": "hi-IN"}).json()
    form = live["requests"][0].read()
    assert b"hi-IN" in form and b"unknown" not in form
    assert result["reply_language"] == "hi-IN"


def test_sarvam_english_never_overrides_hinglish_grammar(client, live):
    live["handler"] = lambda request: httpx.Response(
        200, json={"transcript": "Karthik ko 2 kilo cheeni likh do", "language_code": "en-IN"})
    result = client.post("/api/voice/process-audio", files={"file": ("v.wav", _wav(), "audio/wav")},
                         data={"language": "hi-IN"}).json()
    assert result["reply_language"] == "hi-IN"


def test_indic_customer_names_are_never_cut_at_vowel_signs():
    assert voice_pipeline._name_tokens("महेश कुमार") == ["महेश", "कुमार"]
    assert voice_pipeline._name_tokens("கார்த்திக் ராமன்") == ["கார்த்திக்", "ராமன்"]
    assert voice_pipeline._name_tokens("Ramesh Gupta (B-12)") == ["ramesh", "gupta", "b", "12"]


# ---------------------------------------------------------------- English Voice Language: yes words, Q&A


@pytest.mark.parametrize("said", ["yes", "Yes.", "YES!", "Yes please", "yeah", "Yep", "yup", "sure", "Okay.",
                                  "ok", "confirm", "यस", "येस", "एस", "haan", "ji", "aam", "ஆம்"])
def test_english_mode_accepts_every_yes(client, said):
    client.patch("/api/settings/voice", json={"preferred_language": "en-IN"})
    assert voice_pipeline.confirm_reply(said) == "confirm", said
    response = client.post("/api/voice/confirm-reply", json={"text": said})
    assert response.status_code == 200 and response.json()["decision"] == "confirm", said


@pytest.mark.parametrize("said", ["No.", "no thanks", "yes no", "us", "sure 50"])
def test_new_yes_words_never_save_on_a_no_or_a_guess(said):
    assert voice_pipeline.confirm_reply(said) != "confirm", said


@pytest.mark.parametrize("question", ["What are today's sales?", "Aaj ka hisaab kya hai?", "Pichle hafte ki sale aur margin?",
                                      "Kaunsa item sabse zyada bikta hai?", "Koi restock suggestion?"])
def test_english_mode_answers_business_questions_in_english(client, question):
    client.patch("/api/settings/voice", json={"preferred_language": "en-IN"})
    result = process(client, question)
    assert result["intent"] == "summary_query" and result["status"] == "answer", question
    assert result["reply_language"] == "en-IN"
    for hinglish in ("udhaar likha", "bikri", "Aaj ", "Pichhle", "Salah", "sabse zyada", "baaki", "bhejiye"):
        assert hinglish not in result["answer"], (hinglish, result["answer"])
    assert "₹" not in result["speech_text"]
    if "₹" in result["answer"]:
        assert "rupees" in result["speech_text"]


def test_english_sales_answer_is_built_from_the_same_numbers(client, db):
    from app import ledger_service

    client.patch("/api/settings/voice", json={"preferred_language": "en-IN"})
    result = process(client, "Aaj ka hisaab kya hai?")
    assert result["answer"].startswith("Today, ₹0 was given on credit and")
    assert "Total outstanding is ₹7,490, across 10 customers." in result["answer"]
    assert "Tip:" in result["answer"]
    with db() as conn:
        for period in ("today", "last_7_days", "last_30_days"):
            focus = {"period": period, "topics": ["sales", "margin", "top_item", "restock", "outstanding"]}
            m = ledger_service.summary_metrics(conn, 1, period)
            answer, source = voice_pipeline.phrase_summary(m, focus, "en-IN")
            assert source == "template"
            assert voice_pipeline.is_grounded(answer, voice_pipeline.summary_facts(m, focus, True))


def test_hindi_mode_business_answers_stay_hinglish(client):
    client.patch("/api/settings/voice", json={"preferred_language": "hi-IN"})
    result = process(client, "What are today's sales?")
    assert result["reply_language"] == "hi-IN" and result["answer"].startswith("Aaj ")


@pytest.mark.parametrize("utterance", ["Ramesh Gupta ka kitna baaki hai", "Karthik ko 1 kilo atta likh do",
                                       "aaj ki bikri kitni hui", "Analytics dikhao", "undo karo"])
def test_english_mode_never_switches_the_reply_back_to_hindi(client, utterance):
    client.patch("/api/settings/voice", json={"preferred_language": "en-IN"})
    assert process(client, utterance)["reply_language"] == "en-IN", utterance


def test_english_mode_asks_the_llm_for_english_only(monkeypatch):
    seen = {}

    def fake_chat(system, user, key, max_tokens):
        seen["system"] = system
        return "Today total sales are ₹999."  # ungrounded number: the template must be used

    monkeypatch.setattr(voice_pipeline, "llm_available", lambda: True)
    monkeypatch.setattr(voice_pipeline.api_usage, "reserve", lambda: True)
    monkeypatch.setattr(voice_pipeline, "_chat_json", fake_chat)
    metrics = {"credit_sales_paise": 10_000, "payments_paise": 5_000, "cash_sales_paise": 0, "margin_paise": 0,
               "costed_sales_paise": 0, "top_items": [], "total_outstanding_paise": 20_000,
               "customers_with_dues": 2, "top_overdue": None}
    focus = {"period": "today", "topics": ["sales", "outstanding"]}
    answer, source = voice_pipeline.phrase_summary(metrics, focus, "en-IN")
    assert "strictly in English" in seen["system"] and "Hinglish words" in seen["system"]
    assert "romanized Hinglish" not in seen["system"]
    assert source == "template"
    assert answer == ("Today, ₹100 was given on credit and ₹50 was received. "
                      "Total outstanding is ₹200, across 2 customers.")
    voice_pipeline.phrase_summary(metrics, focus, "hi-IN")
    assert "romanized Hinglish" in seen["system"]


# ---------------------------------------------------------------- deployment defaults and reply speed


def _voice_row(db):
    with db() as conn:
        row = conn.execute("SELECT preferred_language, voice_gender, voice_defaults_applied FROM shops").fetchone()
    return tuple(row)


def test_no_configured_defaults_keeps_auto_female_hinglish(client, db):
    assert _voice_row(db) == ("auto", "female", None)
    assert "default_ui_language" not in client.get("/api/health").json()


@pytest.mark.parametrize("value,allowed,default,expected", [
    ("en-IN", {"auto", "en-IN"}, "auto", "en-IN"), (" male ", {"female", "male"}, "female", "male"),
    ("english", {"auto", "en-IN"}, "auto", "auto"), ("", {"hinglish", "en"}, "hinglish", "hinglish"),
    (None, {"female", "male"}, "female", "female"),
])
def test_default_settings_accept_only_known_values(value, allowed, default, expected):
    from app import config

    assert config._choice(value, allowed, default) == expected


def test_configured_english_male_defaults_apply_once_and_keep_a_later_choice(client, db, monkeypatch):
    from app import config, database

    monkeypatch.setattr(config, "DEFAULT_VOICE_LANGUAGE", "en-IN")
    monkeypatch.setattr(config, "DEFAULT_VOICE_GENDER", "male")
    database.initialize_db()  # the next start, e.g. `docker compose up` on an existing volume
    assert _voice_row(db) == ("en-IN", "male", "en-IN/male")
    result = process(client, "Karthik ko 1 kilo atta likh do")
    assert (result["reply_language"], result["voice_gender"]) == ("en-IN", "male")
    assert result["speech_text"].endswith("Please confirm. Say yes or no.")

    client.patch("/api/settings/voice", json={"preferred_language": "hi-IN", "voice_gender": "female"})
    database.initialize_db()  # restarting never overwrites the shopkeeper's own choice
    assert _voice_row(db)[:2] == ("hi-IN", "female")

    monkeypatch.setattr(config, "DEFAULT_VOICE_LANGUAGE", "ta-IN")  # a new deployment default applies once
    database.initialize_db()
    assert _voice_row(db) == ("ta-IN", "male", "ta-IN/male")


def test_configured_defaults_reach_a_brand_new_shop(tmp_path, monkeypatch):
    from app import config, database

    monkeypatch.setattr(config, "DATABASE_PATH", str(tmp_path / "new.db"))
    monkeypatch.setattr(config, "DEFAULT_VOICE_LANGUAGE", "en-IN")
    monkeypatch.setattr(config, "DEFAULT_VOICE_GENDER", "male")
    database.initialize_db()
    with database.connect() as conn:
        row = conn.execute("SELECT preferred_language, voice_gender FROM shops").fetchone()
    assert tuple(row) == ("en-IN", "male")


def test_health_carries_a_configured_display_language(client, monkeypatch):
    from app import config

    monkeypatch.setattr(config, "DEFAULT_UI_LANGUAGE", "en")
    assert client.get("/api/health").json() == {"status": "ok", "voice_mode": "demo", "mock_mode": True,
                                                "default_ui_language": "en"}


def test_male_english_live_reply_uses_sarvam_shubh_as_mp3(client, live):
    client.patch("/api/settings/voice", json={"preferred_language": "en-IN", "voice_gender": "male"})
    mp3 = base64.b64encode(b"\xff\xf3\xc0\xc4sarvam-mp3").decode()
    live["handler"] = lambda request: httpx.Response(200, json={"audios": [mp3]})
    spoken = client.post("/api/voice/speak", json={"text": "Saved", "language": "en-IN", "voice_gender": "male"}).json()
    assert spoken == {"fallback": None, "audio_base64": mp3, "content_type": "audio/mpeg"}
    body = json.loads(live["requests"][-1].content)
    assert (body["speaker"], body["language_code"], body["output_audio_codec"], body["pace"]) == ("shubh", "en-IN", "mp3", 1.1)


def test_demo_voice_is_asked_to_speak_a_little_faster(monkeypatch):
    import asyncio
    import sys
    import types

    from app import neural_tts

    seen = {}

    class FakeCommunicate:
        def __init__(self, text, voice, **options):
            seen.update(text=text, voice=voice, **options)

        async def stream(self):
            yield {"type": "audio", "data": b"mp3"}

    import importlib.util

    # conftest swaps `_fetch_mp3` for an offline stub; load a fresh copy to test the real one.
    spec = importlib.util.spec_from_file_location("neural_tts_fresh", neural_tts.__file__)
    assert spec is not None
    assert spec.loader is not None
    fresh = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fresh)
    monkeypatch.setitem(sys.modules, "edge_tts", types.SimpleNamespace(Communicate=FakeCommunicate))
    assert asyncio.run(fresh._fetch_mp3("Saved", "en-IN-PrabhatNeural")) == b"mp3"
    assert seen == {"text": "Saved", "voice": "en-IN-PrabhatNeural", "rate": "+10%"}


def test_warm_up_only_opens_a_keyless_connection_in_live_mode(client, live, monkeypatch):
    import time as time_module

    assert client.post("/api/voice/warm").json() == {"ok": True}
    for _ in range(50):
        if live["requests"]:
            break
        time_module.sleep(0.02)
    assert len(live["requests"]) == 1
    warm = live["requests"][0]
    assert (warm.method, str(warm.url)) == ("HEAD", "https://api.sarvam.ai")
    assert "api-subscription-key" not in warm.headers and not warm.content

    client.post("/api/voice/warm")  # at most once every 20 seconds
    time_module.sleep(0.1)
    assert len(live["requests"]) == 1


def test_warm_up_does_nothing_in_demo_mode(client, monkeypatch):
    monkeypatch.setattr(voice_pipeline, "_last_warm", 0.0)
    calls = []
    monkeypatch.setattr(voice_pipeline, "_client", lambda timeout=None: calls.append(1))
    assert client.post("/api/voice/warm").json() == {"ok": True}
    assert calls == []
