"""Phase 1 golden tests. Every test boots a fresh seeded SQLite DB in MOCK_MODE with no keys."""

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
    assert len(client.get("/api/items").json()) == 5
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
    assert reminder["wa_link"].startswith("https://wa.me/919876543210?text=")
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
                        lambda: httpx.Client(transport=httpx.MockTransport(transport), timeout=2.5))
    return state


def chat_reply(content):
    return httpx.Response(200, json={"choices": [{"index": 0, "finish_reason": "stop",
                                                  "message": {"role": "assistant", "content": content}}]})


def assert_no_leaks(caplog, *secrets):
    for secret in secrets:
        assert secret not in caplog.text


def test_live_summary_uses_grounded_llm_answer_and_sends_only_metrics(client, live, caplog):
    caplog.set_level(logging.DEBUG)
    question = "Pichle hafte ki sale aur margin?"
    seen = {}

    def handler(request):
        body = json.loads(request.content)
        seen["body"] = body
        facts = json.loads(body["messages"][1]["content"])
        return chat_reply(json.dumps({"answer": f"{facts['period']} {facts['udhaar_likha']} udhaar aur "
                                                f"{facts['jama_hua']} jama. Margin on Sales {facts['margin_on_sales']}."}))

    live["handler"] = handler
    result = process(client, question)
    assert result["answer"].startswith("Pichhle 7 din mein ₹2,835 udhaar aur ₹2,450 jama")

    request = live["requests"][0]
    assert str(request.url) == "https://api.sarvam.ai/v1/chat/completions"
    assert request.headers["api-subscription-key"] == FAKE_KEY
    body = seen["body"]
    assert body["model"] == "sarvam-105b"
    assert body["response_format"] == {"type": "json_object"}
    assert body["reasoning_effort"] is None
    user_payload = body["messages"][1]["content"]
    assert question not in user_payload and "hafte" not in user_payload  # metrics only, never the utterance
    assert set(json.loads(user_payload)) >= {"period", "topics", "udhaar_likha", "margin_on_sales", "tip"}
    assert_no_leaks(caplog, FAKE_KEY, question)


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
            return httpx.Response(500, json={"error": {"message": f"bad key {FAKE_KEY}"}})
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
    assert_no_leaks(caplog, FAKE_KEY, "Aaj ka hisaab")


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
    for part in (b'name="model"', b"saaras:v3", b'name="language_code"', b"hi-IN", b'name="file"'):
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
    assert f"HTTP {status}" in caplog.text
    assert_no_leaks(caplog, FAKE_KEY)


def test_live_stt_rejects_audio_over_15_seconds_before_upload(client, live):
    live["handler"] = lambda request: pytest.fail("audio over the limit must not be uploaded")
    response = client.post("/api/voice/process-audio", files={"file": ("v.wav", _wav(seconds=16), "audio/wav")},
                           data={"language": "hi-IN"})
    assert response.status_code == 413


def test_live_tts_payload_success_and_fallback(client, live, caplog):
    caplog.set_level(logging.DEBUG)
    text = "Ramesh Gupta ka ₹1,315 baaki hai."
    live["handler"] = lambda request: httpx.Response(200, json={"request_id": "r2", "audios": ["UklGRg=="]})
    ok = client.post("/api/voice/speak", json={"text": text, "language": "hi-IN"}).json()
    assert ok == {"fallback": None, "audio_base64": "UklGRg==", "content_type": "audio/wav"}

    request = live["requests"][0]
    assert str(request.url) == "https://api.sarvam.ai/text-to-speech"
    assert request.headers["api-subscription-key"] == FAKE_KEY
    assert json.loads(request.content) == {"text": text, "language_code": "hi-IN", "model": "bulbul:v3"}

    live["handler"] = lambda request: httpx.Response(503)
    assert client.post("/api/voice/speak", json={"text": text}).json()["fallback"] == "browser"
    assert_no_leaks(caplog, FAKE_KEY, text)


def test_live_llm_normalize_rescues_unknown_utterance(client, live, caplog):
    caplog.set_level(logging.DEBUG)
    odd = "arre woh wale bhai aaye the"

    def handler(request):
        body = json.loads(request.content)
        assert body["response_format"] == {"type": "json_object"}
        return chat_reply(json.dumps({"command": "Ramesh Gupta 500 rupaye jama"}))

    live["handler"] = handler
    result = process(client, odd)
    assert len(live["requests"]) == 1, "rule parser should have failed and asked the LLM once"
    assert result["intent"] == "payment_received"
    assert result["totals"]["payment_paise"] == 50_000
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
    assert body["reminder"]["wa_link"].startswith("https://wa.me/919876543210?text=")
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
