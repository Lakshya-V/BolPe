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
