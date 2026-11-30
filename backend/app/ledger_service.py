"""Business logic: voice drafts -> resolution -> atomic group commit -> 10 s group undo."""

import json
import sqlite3
import uuid
from datetime import timedelta
from urllib.parse import quote

from fastapi import HTTPException

from app import intent_router, ledger_store, limits, metrics, stock, timeutil, voice_commands, voice_pipeline
from app.database import write_tx
from app.money import UNIT_LABEL, format_qty, format_rupees, line_amount

RATE_CHANGED_DETAIL = "Item rate changed — please preview and confirm again"
SCRUBBED = "[deleted]"
UNKNOWN_PROMPT = "Samajh nahi aaya. Aise boliye: 'Ramesh ko 2 kilo cheeni likh do'"
WHO_PROMPT = "Kis customer ka khata hai? Naam ke saath dobara boliye"


# ---------------------------------------------------------------- lookups

def load_catalog(conn: sqlite3.Connection, shop_id: int) -> tuple[list[dict], list[dict]]:
    customers = [dict(r) for r in conn.execute(
        """SELECT id, name, phone, house, tag, is_doorstep, balance_paise FROM customers
           WHERE shop_id = ? AND is_deleted = 0 ORDER BY name, id""", (shop_id,))]
    items = [dict(r) for r in conn.execute(
        """SELECT id, name, aliases, unit, unit_price_paise, cost_price_paise FROM items
           WHERE shop_id = ? ORDER BY id""", (shop_id,))]
    return customers, items


def get_customer(conn: sqlite3.Connection, shop_id: int, customer_id: int, include_deleted: bool = False) -> dict | None:
    row = conn.execute(
        """SELECT id, name, phone, house, tag, is_doorstep, balance_paise, is_deleted, last_reminded_at,
                  created_at, updated_at
           FROM customers WHERE shop_id = ? AND id = ?""", (shop_id, customer_id)).fetchone()
    if row is None or (row["is_deleted"] and not include_deleted):
        return None
    return dict(row)


def customer_label(customer: dict) -> str:
    descriptor = customer.get("house") or customer.get("tag")
    if not descriptor and customer.get("phone"):
        descriptor = f"…{customer['phone'][-4:]}"
    return f"{customer['name']} ({descriptor})" if descriptor else customer["name"]


def customer_view(customer: dict) -> dict:
    return {
        "id": customer["id"],
        "name": customer["name"],
        "label": customer_label(customer),
        "phone": customer.get("phone"),
        "house": customer.get("house"),
        "tag": customer.get("tag"),
        "is_doorstep": bool(customer.get("is_doorstep")),
        "balance_paise": customer["balance_paise"],
        "last_reminded_at": customer.get("last_reminded_at"),
    }


# ---------------------------------------------------------------- voice preferences

CASH_LABEL = "Cash Sale"


def voice_preferences(conn: sqlite3.Connection, shop_id: int) -> dict:
    row = conn.execute(
        "SELECT voice_gender, preferred_language FROM shops WHERE id = ?", (shop_id,)).fetchone()
    return dict(row)


def update_voice_settings(conn: sqlite3.Connection, shop_id: int, changes: dict) -> dict:
    """Only voice_gender / preferred_language can be written here. Never the PIN."""
    with write_tx(conn):
        for column in ("voice_gender", "preferred_language"):  # fixed names; values are parameterized
            if changes.get(column) is not None:
                conn.execute(f"UPDATE shops SET {column} = ? WHERE id = ?", (changes[column], shop_id))
    return voice_preferences(conn, shop_id)


def reply_language(prefs: dict, detected: str) -> str:
    """An explicit Voice Language (en-IN / hi-IN / ta-IN) always wins; only Auto uses `detected`."""
    preferred = prefs["preferred_language"]
    return detected if preferred == "auto" else preferred


def with_voice_fields(conn: sqlite3.Connection, shop_id: int, response: dict, detected: str) -> dict:
    """Add the reply language, voice, and the text to read aloud."""
    prefs = voice_preferences(conn, shop_id)
    language = reply_language(prefs, detected)
    response.update(reply_language=language, voice_gender=prefs["voice_gender"])
    response["speech_text"] = voice_commands.speech_text(response, language)
    return response


# ---------------------------------------------------------------- voice entry point

def handle_utterance(conn: sqlite3.Connection, shop_id: int, text: str, confidence: float,
                     stt_language: str | None = None) -> dict:
    detected = voice_commands.detect_language(text, stt_language)
    customers, items = load_catalog(conn, shop_id)
    parsed, source = intent_router.interpret(text, customers, items, confidence)
    result = _interpret(conn, shop_id, text, parsed, detected, customers)
    result["source"] = source
    response = with_voice_fields(conn, shop_id, result, detected)
    if response["intent"] == "change_ui_language" and response["status"] == "action":
        # Confirm in the language just chosen, whatever the Voice Language is. Nothing is saved.
        response["reply_language"] = voice_commands.UI_REPLIES[response["ui_language"]][0]
    return response


def _interpret(conn: sqlite3.Connection, shop_id: int, text: str, parsed: voice_pipeline.ParseResult,
               detected: str, customers: list[dict]) -> dict:
    response = _empty_response(parsed.intent, parsed.confidence)
    if not text.strip() or parsed.confidence < limits.RETRY_CONFIDENCE:
        response.update(status="retry", prompt=voice_pipeline.RETRY_PROMPT)
        return response

    by_id = {c["id"]: c for c in customers}
    intent = parsed.intent
    if intent in voice_pipeline.COMMAND_INTENTS:
        return _command_answer(conn, shop_id, intent, parsed.command or {}, response)
    if intent in voice_pipeline.STOCK_INTENTS:
        return _stock_answer(conn, shop_id, intent, parsed.command or {}, response)
    if intent == "broadcast_offer":
        return _offer_answer(conn, shop_id, parsed.command or {}, detected, response)

    if intent in voice_pipeline.LEDGER_INTENTS:
        draft = {
            "intent": intent,
            "detected_language": detected,
            "lines": parsed.lines,
            "candidate_ids": parsed.customer_ids,
            "customer_id": parsed.customer_ids[0] if len(parsed.customer_ids) == 1 else None,
            "new_customer_name": parsed.new_customer_name,
            "create_customer": False,
            "customer_phone": None,
            "amount_overrides": {},
        }
        return _save_new_draft(conn, shop_id, draft, parsed.confidence)

    if intent in ("balance_query", "send_reminder"):
        matches = [by_id[i] for i in parsed.customer_ids if i in by_id]
        if len(matches) > 1:
            response.update(status="disambiguate", options=[_option(c) for c in matches],
                            prompt=" ya ".join(customer_label(c) for c in matches) + "?")
            if intent == "send_reminder":
                # Keep the intent server-side so /api/voice/resolve returns the reminder.
                draft = {"intent": intent, "lines": [], "candidate_ids": [c["id"] for c in matches],
                         "customer_id": None, "detected_language": detected}
                with write_tx(conn):
                    response["idempotency_key"] = _insert_pending(conn, shop_id, draft)
            return response
        if not matches:
            name = parsed.new_customer_name
            response.update(status="answer", answer=f"{name} list mein nahi hai." if name else WHO_PROMPT)
            response["prompt"] = response["answer"]
            return response
        customer = matches[0]
        if intent == "send_reminder":
            return _reminder_answer(conn, shop_id, customer, response)
        answer = balance_sentence(customer)
        response.update(status="answer", customer=customer_view(customer), answer=answer, prompt=answer)
        return response

    if intent == "summary_query":
        focus = parsed.focus or {"period": "today", "topics": ["sales", "outstanding"]}
        language = reply_language(voice_preferences(conn, shop_id), detected)
        answer, source = voice_pipeline.phrase_summary(summary_metrics(conn, shop_id, focus["period"]), focus,
                                                       language)
        metrics.incr(f"summary_answer_{source}")
        response.update(status="answer", answer=answer, prompt=answer,
                        answer_language="en-IN" if language == "en-IN" else "hi-IN")
        return response

    if intent == "undo":
        group_id = latest_undoable_group(conn, shop_id)
        response.update(status="action", undo_group_id=group_id,
                        prompt="Pichli entry undo karein?" if group_id else "Undo ke liye koi nayi entry nahi hai")
        return response

    if intent in ("confirm", "cancel"):
        response.update(status="action", prompt="Theek hai" if intent == "confirm" else "Cancel kar diya")
        return response

    response.update(status="unknown", prompt=UNKNOWN_PROMPT)
    return response


def _empty_response(intent: str, confidence: float) -> dict:
    live = voice_pipeline.live_voice_enabled()
    return {
        "status": "unknown",
        "intent": intent,
        "source": "deterministic",  # or the live LLM's model name
        "ui_language": None,
        "prompt": "",
        "confidence": round(confidence, 2),
        "voice_mode": "live" if live else "demo",
        "demo_badge": None if live else limits.DEMO_BADGE,
        "idempotency_key": None,
        "customer": None,
        "new_customer_name": None,
        "options": [],
        "lines": [],
        "missing_amount_lines": [],
        "totals": None,
        "projected_balance_paise": None,
        "advance_paise": 0,
        "advance_warning": None,
        "requires_advance_ack": False,
        "answer": None,
        "reminder": None,
        "undo_group_id": None,
        "navigate_to": None,
        "settings_update": None,
        "export_csv": False,
        "stock_updates": [],
        "low_stock": [],
        "offer": None,
        "speech_en": None,
        "reply_language": None,
        "voice_gender": None,
        "speech_text": None,
    }


_TAB_LABELS = {"home": "Home", "customers": "Customers", "analytics": "Analytics", "settings": "Settings"}


def _command_answer(conn: sqlite3.Connection, shop_id: int, intent: str, payload: dict, response: dict) -> dict:
    response["status"] = "action"
    if intent == "navigate":
        response.update(navigate_to=payload["tab"], prompt=f"{_TAB_LABELS[payload['tab']]} khol rahe hain")
    elif intent == "set_voice":
        update_voice_settings(conn, shop_id, payload)
        response.update(settings_update=payload, prompt="Voice setting badal di")
    elif intent == "change_ui_language":
        # The screen language lives on the device, so there is nothing to save here.
        language = payload["ui_language"]
        response.update(ui_language=language, prompt=voice_commands.UI_REPLIES[language][1])
    elif intent == "add_customer":
        # Only opens the Add Customer form; it saves after its own "Save karein?".
        name = payload.get("name")
        response.update(new_customer_name=name, prompt=f"{name} ko jodte hain" if name else "Customer ka naam boliye")
    elif intent == "export_csv":
        # The download itself still needs the PIN (server-checked); voice only opens the PIN pop-up.
        response.update(export_csv=True, prompt="CSV download ke liye PIN daaliye")
    else:
        response["prompt"] = "PIN voice se nahi badal sakte. Settings mein jaakar badlein."
    return response


_STOCK_HELP = ("Stock ke liye boliye: '20 kilo cheeni stock mein add karo' ya "
               "'Atta ka stock 30 kilo set karo'")


def _stock_answer(conn: sqlite3.Connection, shop_id: int, intent: str, payload: dict, response: dict) -> dict:
    """Shelf changes apply at once (no money moves); the reply reads back old and new counts."""
    if intent == "stock_unclear":
        response.update(status="unknown", prompt=_STOCK_HELP,
                        speech_en="Please say, for example, add 20 kilo sugar stock, or set atta stock to 30 kilo.")
        return response
    if intent == "low_stock_query":
        low = stock.low_stock_items(conn, shop_id)
        tracked = any(i["is_tracked"] for i in stock.list_items(conn, shop_id))
        if low:
            listing = ", ".join(f"{i['name']} {stock.quantity_text(i['stock_milli'], i['unit'])}" for i in low)
            answer, english = f"Kam stock: {listing}. Mangwa lijiye.", f"Low stock: {listing}."
        elif tracked:
            answer, english = "Tracked items mein koi kam stock nahi hai.", "No tracked item is low on stock."
        else:
            answer, english = "Abhi kisi item ka stock track nahi ho raha.", "No item has stock tracking on yet."
        response.update(status="answer", answer=answer, prompt=answer, speech_en=english, low_stock=low)
        return response

    updates, hindi, english = [], [], []
    with write_tx(conn):
        for change in payload["items"]:
            before = stock.get_item(conn, shop_id, change["item_id"])
            if intent == "stock_add":
                stock.add_stock(conn, shop_id, change["item_id"], change["quantity_milli"])
            else:
                stock.set_stock(conn, shop_id, change["item_id"], change.get("quantity_milli"))
            after = stock.get_item(conn, shop_id, change["item_id"])
            name, unit = after["name"], after["unit"]
            updates.append({"item_id": after["id"], "name": name, "unit": unit,
                            "before_milli": before["stock_milli"], "after_milli": after["stock_milli"],
                            "is_low_stock": after["is_low_stock"]})
            if after["stock_milli"] is None:
                hindi.append(f"{name} ka stock tracking band kar diya.")
                english.append(f"Stopped tracking {name} stock.")
                continue
            now_text = stock.quantity_text(after["stock_milli"], unit)
            if before["stock_milli"] is None:
                hindi.append(f"{name} ka stock {now_text} (tracking shuru).")
                english.append(f"{name} stock is {now_text}. Tracking is on.")
            else:
                was = stock.quantity_text(before["stock_milli"], unit)
                hindi.append(f"{name} ka stock {was} se {now_text} ho gaya.")
                english.append(f"{name} stock changed from {was} to {now_text}.")
    answer = " ".join(hindi)
    response.update(status="answer", answer=answer, prompt=answer, speech_en=" ".join(english),
                    stock_updates=updates)
    return response


def _offer_answer(conn: sqlite3.Connection, shop_id: int, offer: dict, detected: str, response: dict) -> dict:
    """Voice only prepares the offer; the shopkeeper sends each WhatsApp message by hand."""
    preferred = voice_preferences(conn, shop_id)["preferred_language"]
    language = "en-IN" if (detected if preferred == "auto" else preferred) == "en-IN" else "hi-IN"
    response.update(status="action", offer={**offer, "language": language},
                    prompt="Offer ke links tayyar kar rahe hain. Har customer ko Send dabakar bhejiye.",
                    speech_en="Preparing your offer links. Tap send for each customer.")
    return response


def _save_new_draft(conn: sqlite3.Connection, shop_id: int, draft: dict, confidence: float) -> dict:
    with write_tx(conn):  # rates are read and snapshotted atomically
        result = resolve_draft(conn, shop_id, draft, confidence)
        _snapshot_preview(draft, result)
        result["idempotency_key"] = _insert_pending(conn, shop_id, draft)
    return result


def create_cash_draft(conn: sqlite3.Connection, shop_id: int, *, item_id: int | None,
                      quantity_milli: int | None, amount_paise: int | None) -> dict:
    """The tap-based "+ Cash Sale" fallback: same preview and commit path as voice."""
    if item_id is not None and conn.execute(
            "SELECT 1 FROM items WHERE id = ? AND shop_id = ?", (item_id, shop_id)).fetchone() is None:
        raise HTTPException(status_code=404, detail="Item not found")
    draft = {
        "intent": "cash_sale",
        "detected_language": "hi-IN",
        "lines": [{"entry_type": "cash_sale", "item_id": item_id,
                   "quantity_milli": quantity_milli if item_id is not None else None,
                   "amount_paise": amount_paise}],
        "candidate_ids": [], "customer_id": None, "new_customer_name": None,
        "create_customer": False, "customer_phone": None, "amount_overrides": {},
    }
    return with_voice_fields(conn, shop_id, _save_new_draft(conn, shop_id, draft, 1.0), "hi-IN")


def _option(customer: dict) -> dict:
    return {"id": customer["id"], "label": customer_label(customer), "balance_paise": customer["balance_paise"]}


def _reminder_answer(conn: sqlite3.Connection, shop_id: int, customer: dict, response: dict) -> dict:
    reminder = build_reminder(conn, shop_id, customer)
    answer = reminder["message"] if reminder["wa_link"] else reminder["error"]
    response.update(status="answer", customer=customer_view(customer), reminder=reminder,
                    answer=answer, prompt=answer)
    return response


def _insert_pending(conn: sqlite3.Connection, shop_id: int, draft: dict) -> str:
    key = uuid.uuid4().hex
    now_iso = timeutil.to_iso(timeutil.now_utc())
    conn.execute(
        """INSERT INTO pending_entries (shop_id, idempotency_key, draft_json, status, created_at, updated_at)
           VALUES (?, ?, ?, 'pending', ?, ?)""",
        (shop_id, key, json.dumps(draft), now_iso, now_iso),
    )
    return key


def _snapshot_preview(draft: dict, resolved: dict) -> None:
    """Remember exactly what the shopkeeper was shown; cleared while the draft is not `ready`."""
    draft["preview"] = None
    if resolved["status"] == "ready":
        draft["preview"] = [
            {"item_id": line["item_id"], "amount_paise": line["amount_paise"], "rate_paise": line["rate_paise"]}
            for line in resolved["lines"]
        ]


def _rates_changed(conn: sqlite3.Connection, shop_id: int, preview: list[dict]) -> bool:
    """True if a rate that produced a previewed amount has since been edited or removed."""
    rates = {r["id"]: r["unit_price_paise"] for r in conn.execute(
        "SELECT id, unit_price_paise FROM items WHERE shop_id = ?", (shop_id,))}
    return any(line["rate_paise"] is not None and rates.get(line["item_id"]) != line["rate_paise"]
               for line in preview)


# ---------------------------------------------------------------- draft resolution

def resolve_draft(conn: sqlite3.Connection, shop_id: int, draft: dict, confidence: float = 1.0) -> dict:
    """Compute amounts and the next edge status for a draft. Read-only."""
    _, items = load_catalog(conn, shop_id)
    items_by_id = {i["id"]: i for i in items}
    response = _empty_response(draft["intent"], confidence)

    lines, missing, sales, payments, cash = [], [], 0, 0, 0
    for index, line in enumerate(draft["lines"]):
        override = draft["amount_overrides"].get(str(index))
        if line["item_id"] is not None:
            item = items_by_id[line["item_id"]]
            quantity = line["quantity_milli"]
            amount = override or line["amount_paise"]
            rate_used = None  # set only when the amount is derived from the saved rate
            if amount is None and item["unit_price_paise"] is not None:
                quantity = quantity or 1000
                rate_used = item["unit_price_paise"]
                amount = line_amount(rate_used, quantity)
            cost = (line_amount(item["cost_price_paise"], quantity)
                    if item["cost_price_paise"] is not None and quantity else None)
            if amount is None:
                missing.append(index)
            qty_text = f"{format_qty(quantity)} {UNIT_LABEL[item['unit']]} " if quantity else ""
            lines.append({
                "index": index, "entry_type": line["entry_type"], "item_id": item["id"],
                "item_name": item["name"],
                "quantity_milli": quantity, "unit": item["unit"], "amount_paise": amount,
                "estimated_cost_paise": cost, "needs_amount": amount is None, "rate_paise": rate_used,
                "description": f"{qty_text}{item['name']}",
            })
        else:
            amount = override or line["amount_paise"]
            lines.append({
                "index": index, "entry_type": line["entry_type"], "item_id": None, "item_name": None,
                "quantity_milli": None, "unit": None, "amount_paise": amount, "estimated_cost_paise": None,
                "needs_amount": False, "rate_paise": None,
                "description": {"payment_received": "Payment", "cash_sale": CASH_LABEL}.get(
                    line["entry_type"], "Saman"),
            })
        if amount:
            if line["entry_type"] == "payment_received":
                payments += amount
            elif line["entry_type"] == "cash_sale":
                cash += amount
            else:
                sales += amount
    totals = {"credit_sale_paise": sales, "payment_paise": payments}
    if draft["intent"] == "cash_sale":
        totals["cash_sale_paise"] = cash
    response.update(lines=lines, missing_amount_lines=missing, totals=totals)

    if draft["intent"] == "cash_sale":  # no customer, no balance
        if not lines:
            response.update(status="retry", prompt=voice_pipeline.RETRY_PROMPT)
        elif missing:
            response.update(status="needs_amount", prompt=_needs_amount_prompt(lines[missing[0]]))
        else:
            summary = ", ".join(_line_phrase(line) for line in lines)
            response.update(status="ready",
                            prompt=f"Cash Sale — No Udhaar: {summary}. {voice_pipeline.CONFIRM_PROMPT}")
        return response

    customer = get_customer(conn, shop_id, draft["customer_id"]) if draft.get("customer_id") else None
    if customer is None and not draft.get("create_customer"):
        candidates = [c for c in (get_customer(conn, shop_id, i) for i in draft["candidate_ids"]) if c]
        if len(candidates) > 1:
            response.update(status="disambiguate", options=[_option(c) for c in candidates],
                            prompt=" ya ".join(customer_label(c) for c in candidates) + "?")
        elif draft.get("new_customer_name"):
            name = draft["new_customer_name"]
            response.update(status="new_customer", new_customer_name=name,
                            prompt=f"{name} list mein nahi hai. Naya customer jodein?")
        else:
            understood = ", ".join(_line_phrase(line) for line in lines if line["amount_paise"])
            prompt = f"{understood} samajh gaya. {WHO_PROMPT}" if understood else WHO_PROMPT
            response.update(status="retry", prompt=prompt)
        return response

    if customer:
        response["customer"] = customer_view(customer)
        name, balance = customer["name"], customer["balance_paise"]
    else:
        name, balance = draft["new_customer_name"], 0
        response["new_customer_name"] = name

    if missing:
        response.update(status="needs_amount", prompt=_needs_amount_prompt(lines[missing[0]]))
        return response

    projected = balance + sales - payments
    advance = -projected if payments > 0 and projected < 0 else 0
    summary = f"{name}: " + ", ".join(_line_phrase(line) for line in lines)
    response.update(status="ready", projected_balance_paise=projected, advance_paise=advance,
                    requires_advance_ack=advance > 0)
    if advance:
        response["advance_warning"] = f"Advance balance {format_rupees(advance)} banega — Confirm karein?"
        response["prompt"] = f"{summary}. {response['advance_warning']}"
    else:
        response["prompt"] = f"{summary}. {voice_pipeline.CONFIRM_PROMPT}"
    return response


def _needs_amount_prompt(line: dict) -> str:
    return f"{line['item_name']} ka rate save nahi hai—kitne rupaye likhne hain?"


def _line_phrase(line: dict) -> str:
    amount = format_rupees(line["amount_paise"])
    if line["entry_type"] == "cash_sale":
        return f"{line['description']} {amount}" if line["item_id"] is not None else f"{amount} cash"
    if line["entry_type"] == "payment_received":
        return f"{amount} jama"
    if line["item_id"] is not None:
        return f"{line['description']} {amount} udhaar"
    return f"{amount} udhaar"


def _load_pending(conn: sqlite3.Connection, shop_id: int, key: str) -> sqlite3.Row:
    row = conn.execute(
        """SELECT id, draft_json, status, group_id, created_at FROM pending_entries
           WHERE shop_id = ? AND idempotency_key = ?""", (shop_id, key)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Pending entry not found")
    return row


def _ensure_fresh(row: sqlite3.Row) -> None:
    age = timeutil.now_utc() - timeutil.parse_iso(row["created_at"])
    if age > timedelta(seconds=limits.PENDING_TTL_SECONDS):
        raise HTTPException(status_code=409, detail="Entry purani ho gayi, dobara boliye")


def apply_resolution(conn: sqlite3.Connection, shop_id: int, key: str, *, customer_id: int | None,
                     create_customer: bool, customer_phone: str | None, amounts: dict[int, int]) -> dict:
    with write_tx(conn):
        row = _load_pending(conn, shop_id, key)
        if row["status"] != "pending":
            raise HTTPException(status_code=409, detail=f"Entry already {row['status']}")
        _ensure_fresh(row)
        draft = json.loads(row["draft_json"])
        if draft["intent"] == "send_reminder":
            if create_customer or amounts or customer_id not in draft["candidate_ids"]:
                raise HTTPException(status_code=422, detail="Choose one of the listed customers")
            customer = get_customer(conn, shop_id, customer_id)
            if customer is None:
                raise HTTPException(status_code=404, detail="Customer not found")
            result = _reminder_answer(conn, shop_id, customer, _empty_response("send_reminder", 1.0))
            result["idempotency_key"] = key
            # read-only: nothing to commit
            return with_voice_fields(conn, shop_id, result, draft.get("detected_language", "hi-IN"))
        if draft["intent"] == "cash_sale" and (customer_id is not None or create_customer):
            raise HTTPException(status_code=422, detail="A cash sale has no customer")
        if customer_id is not None:
            if get_customer(conn, shop_id, customer_id) is None:
                raise HTTPException(status_code=404, detail="Customer not found")
            draft.update(customer_id=customer_id, create_customer=False)
        elif create_customer:
            if not draft.get("new_customer_name"):
                raise HTTPException(status_code=409, detail="No new customer name to add")
            draft.update(customer_id=None, create_customer=True, customer_phone=customer_phone)
        for index, paise in amounts.items():
            if not 0 <= index < len(draft["lines"]):
                raise HTTPException(status_code=422, detail=f"Line {index} does not exist")
            draft["amount_overrides"][str(index)] = paise
        result = resolve_draft(conn, shop_id, draft)
        _snapshot_preview(draft, result)  # calling /resolve again is how a stale preview is refreshed
        conn.execute(
            "UPDATE pending_entries SET draft_json = ?, updated_at = ? WHERE id = ? AND shop_id = ?",
            (json.dumps(draft), timeutil.to_iso(timeutil.now_utc()), row["id"], shop_id),
        )
    result["idempotency_key"] = key
    return with_voice_fields(conn, shop_id, result, draft.get("detected_language", "hi-IN"))


# ---------------------------------------------------------------- commit / cancel / undo

def commit(conn: sqlite3.Connection, shop_id: int, key: str, acknowledge_advance: bool) -> dict:
    now = timeutil.now_utc()
    with write_tx(conn):
        row = _load_pending(conn, shop_id, key)
        if row["status"] == "committed":
            return _group_result(conn, shop_id, row["group_id"], replayed=True)
        if row["status"] == "cancelled":
            raise HTTPException(status_code=409, detail="Entry was cancelled")
        _ensure_fresh(row)
        draft = json.loads(row["draft_json"])
        if draft["intent"] not in voice_pipeline.LEDGER_INTENTS:
            raise HTTPException(status_code=409, detail="This draft is not a ledger entry")
        preview = draft.get("preview")
        if preview and _rates_changed(conn, shop_id, preview):
            raise HTTPException(status_code=409, detail=RATE_CHANGED_DETAIL)
        resolved = resolve_draft(conn, shop_id, draft)
        if resolved["status"] != "ready":
            raise HTTPException(status_code=409, detail={"code": "not_ready", "status": resolved["status"],
                                                         "prompt": resolved["prompt"]})
        # Never save a rupee amount that differs from the one previewed.
        shown = [(p["item_id"], p["amount_paise"]) for p in preview or []]
        if shown != [(line["item_id"], line["amount_paise"]) for line in resolved["lines"]]:
            raise HTTPException(status_code=409, detail=RATE_CHANGED_DETAIL)
        if resolved["requires_advance_ack"] and not acknowledge_advance:
            raise HTTPException(status_code=409, detail={"code": "advance_confirmation_required",
                                                         "advance_warning": resolved["advance_warning"],
                                                         "advance_paise": resolved["advance_paise"]})
        if draft["intent"] == "cash_sale":
            customer_id = None
        elif draft.get("create_customer"):
            now_iso = timeutil.to_iso(now)
            customer_id = conn.execute(
                """INSERT INTO customers (shop_id, name, phone, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (shop_id, draft["new_customer_name"], draft.get("customer_phone"), now_iso, now_iso),
            ).lastrowid
        else:
            customer_id = draft["customer_id"]
        rows = [{
            "entry_type": line["entry_type"],
            "amount_paise": (-line["amount_paise"] if line["entry_type"] == "payment_received"
                             else line["amount_paise"]),
            "item_id": line["item_id"],
            "quantity_milli": line["quantity_milli"],
            "estimated_cost_paise": line["estimated_cost_paise"],
            "description": line["description"],
        } for line in resolved["lines"]]
        group_id = ledger_store.insert_group(conn, shop_id, customer_id, rows, now)
        conn.execute(
            "UPDATE pending_entries SET status = 'committed', group_id = ?, updated_at = ? WHERE id = ? AND shop_id = ?",
            (group_id, timeutil.to_iso(now), row["id"], shop_id),
        )
        result = _group_result(conn, shop_id, group_id, replayed=False)
    metrics.incr("ledger_commits")
    return result


def cancel(conn: sqlite3.Connection, shop_id: int, key: str) -> dict:
    with write_tx(conn):
        row = _load_pending(conn, shop_id, key)
        if row["status"] == "committed":
            raise HTTPException(status_code=409, detail="Entry already committed; use undo")
        conn.execute(
            "UPDATE pending_entries SET status = 'cancelled', updated_at = ? WHERE id = ? AND shop_id = ?",
            (timeutil.to_iso(timeutil.now_utc()), row["id"], shop_id),
        )
    return {"idempotency_key": key, "status": "cancelled"}


def undo(conn: sqlite3.Connection, shop_id: int, group_id: str) -> dict:
    now = timeutil.now_utc()
    with write_tx(conn):
        rows = conn.execute(
            "SELECT id, entry_type, created_at FROM ledger_entries WHERE shop_id = ? AND group_id = ?",
            (shop_id, group_id),
        ).fetchall()
        if not rows:
            raise HTTPException(status_code=404, detail="Entry group not found")
        if any(r["entry_type"] == "reversal" for r in rows):
            raise HTTPException(status_code=409, detail="Reversal ko undo nahi kar sakte")
        already = conn.execute(
            """SELECT 1 FROM ledger_entries r JOIN ledger_entries o ON r.reversal_of_id = o.id
               WHERE r.shop_id = ? AND o.shop_id = ? AND o.group_id = ? LIMIT 1""",
            (shop_id, shop_id, group_id),
        ).fetchone()
        if already:
            raise HTTPException(status_code=409, detail="Ye entry pehle hi undo ho chuki hai")
        committed_at = min(timeutil.parse_iso(r["created_at"]) for r in rows)
        if now - committed_at > timedelta(seconds=limits.UNDO_WINDOW_SECONDS):
            raise HTTPException(status_code=409, detail=f"Undo ka samay ({limits.UNDO_WINDOW_SECONDS} second) nikal gaya")
        reversal_group, customer_id = ledger_store.reverse_group(conn, shop_id, group_id, now)
        customer = _group_customer(conn, shop_id, customer_id)
    metrics.incr("ledger_undos")
    return {"undone_group_id": group_id, "reversal_group_id": reversal_group,
            "customer": customer, "balance_paise": customer["balance_paise"] if customer else None}


def _group_customer(conn: sqlite3.Connection, shop_id: int, customer_id: int | None) -> dict | None:
    if customer_id is None:  # cash sale
        return None
    return customer_view(get_customer(conn, shop_id, customer_id, include_deleted=True))


def latest_undoable_group(conn: sqlite3.Connection, shop_id: int) -> str | None:
    row = conn.execute(
        """SELECT o.group_id, MIN(o.created_at) AS created_at FROM ledger_entries o
           WHERE o.shop_id = ? AND o.entry_type <> 'reversal'
             AND NOT EXISTS (SELECT 1 FROM ledger_entries r WHERE r.shop_id = o.shop_id AND r.reversal_of_id = o.id)
           GROUP BY o.group_id ORDER BY MAX(o.id) DESC LIMIT 1""",
        (shop_id,),
    ).fetchone()
    if row is None:
        return None
    age = timeutil.now_utc() - timeutil.parse_iso(row["created_at"])
    return row["group_id"] if age <= timedelta(seconds=limits.UNDO_WINDOW_SECONDS) else None


def _group_result(conn: sqlite3.Connection, shop_id: int, group_id: str, replayed: bool) -> dict:
    entries = [dict(r) for r in conn.execute(
        """SELECT id, customer_id, entry_type, amount_paise, item_id, quantity_milli, estimated_cost_paise,
                  description, created_at FROM ledger_entries
           WHERE shop_id = ? AND group_id = ? ORDER BY id""", (shop_id, group_id))]
    customer = _group_customer(conn, shop_id, entries[0]["customer_id"])
    committed_at = timeutil.parse_iso(entries[0]["created_at"])
    return {
        "group_id": group_id,
        "replayed": replayed,
        "entries": entries,
        "customer": customer,
        "balance_paise": customer["balance_paise"] if customer else None,
        "undo_expires_at": timeutil.to_iso(committed_at + timedelta(seconds=limits.UNDO_WINDOW_SECONDS)),
    }


# ---------------------------------------------------------------- fresh shop reset

def reset_shop_data(conn: sqlite3.Connection, shop_id: int) -> dict:
    """Empty the shop for a new owner. Irreversible; the caller must have verified the PIN.

    This deliberately hard-deletes customers together with all of their ledger history.
    Item names and rates, the shop name and the PIN are kept. Demo stock counts and the
    demo UPI ID are cleared so a new shop never shows demo stock or collects to a demo payee.
    """
    with write_tx(conn):
        removed = {
            table: conn.execute(f"DELETE FROM {table} WHERE shop_id = ?", (shop_id,)).rowcount
            # fixed table names, in foreign-key order
            for table in ("pending_entries", "ledger_entries", "item_stats", "daily_summaries", "customers")
        }
        conn.execute("UPDATE items SET stock_milli = NULL, stock_epoch = stock_epoch + 1 WHERE shop_id = ?",
                     (shop_id,))
        conn.execute("UPDATE shops SET upi_id = NULL WHERE id = ?", (shop_id,))
    return {"ok": True, "removed": {"customers": removed["customers"],
                                    "ledger_entries": removed["ledger_entries"]}}


# ---------------------------------------------------------------- privacy

def scrub_customer_drafts(conn: sqlite3.Connection, shop_id: int, customer: dict) -> int:
    """Remove an anonymized customer's name and phone from saved drafts. Call inside a write tx.

    A draft belongs to the customer if it targets their id, committed their entries, or holds
    their name or phone as new-customer details. Affected pending drafts are cancelled.
    """
    own_groups = {r["group_id"] for r in conn.execute(
        "SELECT DISTINCT group_id FROM ledger_entries WHERE shop_id = ? AND customer_id = ?",
        (shop_id, customer["id"]))}
    name = " ".join(customer["name"].split()).casefold()
    scrubbed = 0
    rows = conn.execute(
        "SELECT id, draft_json, status, group_id FROM pending_entries WHERE shop_id = ?", (shop_id,)
    ).fetchall()
    for row in rows:
        draft = json.loads(row["draft_json"])
        draft_name = draft.get("new_customer_name")
        targets = draft.get("customer_id") == customer["id"] or row["group_id"] in own_groups
        same_name = bool(draft_name) and " ".join(draft_name.split()).casefold() == name
        same_phone = bool(customer.get("phone")) and draft.get("customer_phone") == customer["phone"]
        if not (targets or same_name or same_phone):
            continue
        for key in ("new_customer_name", "customer_phone"):
            if draft.get(key):
                draft[key] = SCRUBBED
        status = "cancelled" if row["status"] == "pending" else row["status"]
        conn.execute(
            "UPDATE pending_entries SET draft_json = ?, status = ?, updated_at = ? WHERE id = ? AND shop_id = ?",
            (json.dumps(draft), status, timeutil.to_iso(timeutil.now_utc()), row["id"], shop_id),
        )
        scrubbed += 1
    return scrubbed


# ---------------------------------------------------------------- answers & reminders

def balance_sentence(customer: dict) -> str:
    balance = customer["balance_paise"]
    if balance > 0:
        return f"{customer['name']} ka {format_rupees(balance)} baaki hai."
    if balance < 0:
        return f"{customer['name']} ka {format_rupees(-balance)} advance hai."
    return f"{customer['name']} ka koi baaki nahi hai."


def summary_metrics(conn: sqlite3.Connection, shop_id: int, period: str) -> dict:
    """Pre-computed numbers for business Q&A, read from daily_summaries, item_stats and aged balances."""
    stats = analytics_summary(conn, shop_id)
    window = stats[period]
    overdue = stats["top_overdue_customers"]
    return {
        "credit_sales_paise": window["credit_sales_paise"],
        "cash_sales_paise": window["cash_sales_paise"],
        "payments_paise": window["payments_paise"],
        "costed_sales_paise": window["costed_sales_paise"],
        "margin_paise": window["costed_sales_paise"] - window["estimated_cost_paise"],
        "total_outstanding_paise": stats["total_outstanding_paise"],
        "customers_with_dues": stats["customers_with_dues"],
        "top_items": [{k: i[k] for k in ("name", "unit", "quantity_milli", "sales_paise")} for i in stats["top_items"][:3]],
        "top_overdue": {k: overdue[0][k] for k in ("name", "overdue_paise", "overdue_30_plus_paise")} if overdue else None,
    }


def build_reminder(conn: sqlite3.Connection, shop_id: int, customer: dict) -> dict:
    shop = conn.execute("SELECT name, upi_id FROM shops WHERE id = ?", (shop_id,)).fetchone()
    if not customer.get("phone"):
        return {"wa_link": None, "message": None, "error": f"{customer['name']} ka phone number save nahi hai."}
    if customer["balance_paise"] <= 0:
        return {"wa_link": None, "message": None, "error": f"{customer['name']} ka koi baaki nahi hai."}
    message = (f"Namaste {customer['name']} ji, {shop['name']} mein aapka "
               f"{format_rupees(customer['balance_paise'])} baaki hai. Kripya jaldi bhugtaan karein.")
    if shop["upi_id"]:
        message += f" UPI: {shop['upi_id']}"
    digits = "".join(ch for ch in customer["phone"] if ch.isdigit())
    return {"wa_link": f"https://wa.me/{digits}?text={quote(message, safe='')}", "message": message, "error": None}


# ---------------------------------------------------------------- analytics

def aging_buckets(conn: sqlite3.Connection, shop_id: int, customer_id: int | None = None) -> dict:
    """Age each positive balance FIFO: payments clear the oldest unreversed sales first."""
    totals = {"0_7_days": 0, "8_30_days": 0, "30_plus_days": 0}
    for buckets in _aging_by_customer(conn, shop_id, customer_id).values():
        for key, value in buckets.items():
            totals[key] += value
    return totals


def top_overdue_customers(conn: sqlite3.Connection, shop_id: int, limit: int = 5) -> list[dict]:
    """Customers ranked by udhaar older than 7 days."""
    ranked = []
    for cid, buckets in _aging_by_customer(conn, shop_id).items():
        overdue = buckets["8_30_days"] + buckets["30_plus_days"]
        if overdue > 0:
            customer = get_customer(conn, shop_id, cid, include_deleted=True)
            ranked.append({**customer_view(customer), "overdue_paise": overdue,
                           "overdue_30_plus_paise": buckets["30_plus_days"]})
    ranked.sort(key=lambda c: (c["overdue_30_plus_paise"], c["overdue_paise"]), reverse=True)
    return ranked[:limit]


def _aging_by_customer(conn: sqlite3.Connection, shop_id: int, customer_id: int | None = None) -> dict[int, dict]:
    now = timeutil.now_utc()
    params: list = [shop_id]
    where = "shop_id = ? AND balance_paise > 0"
    if customer_id is not None:
        where += " AND id = ?"
        params.append(customer_id)
    balances = {r["id"]: r["balance_paise"] for r in conn.execute(f"SELECT id, balance_paise FROM customers WHERE {where}", params)}
    result = {cid: {"0_7_days": 0, "8_30_days": 0, "30_plus_days": 0} for cid in balances}
    if not balances:
        return result
    sales = conn.execute(
        """SELECT o.customer_id, o.amount_paise, o.created_at FROM ledger_entries o
           WHERE o.shop_id = ? AND o.entry_type = 'credit_sale'
             AND NOT EXISTS (SELECT 1 FROM ledger_entries r WHERE r.shop_id = o.shop_id AND r.reversal_of_id = o.id)
           ORDER BY o.customer_id, o.created_at DESC, o.id DESC""",
        (shop_id,),
    ).fetchall()
    remaining = dict(balances)
    for sale in sales:
        left = remaining.get(sale["customer_id"], 0)
        if left <= 0:
            continue
        portion = min(left, sale["amount_paise"])
        remaining[sale["customer_id"]] = left - portion
        days = (now - timeutil.parse_iso(sale["created_at"])).days
        key = "0_7_days" if days <= 7 else "8_30_days" if days <= 30 else "30_plus_days"
        result[sale["customer_id"]][key] += portion
    return result


def analytics_summary(conn: sqlite3.Connection, shop_id: int) -> dict:
    now = timeutil.now_utc()
    today = timeutil.ist_day(now)
    week_start = timeutil.ist_day(now - timedelta(days=6))
    month_start = timeutil.ist_day(now - timedelta(days=29))

    def window(start: str) -> dict:
        row = conn.execute(
            """SELECT COALESCE(SUM(credit_sales_paise), 0) AS s, COALESCE(SUM(payments_paise), 0) AS p,
                      COALESCE(SUM(costed_sales_paise), 0) AS cs, COALESCE(SUM(estimated_cost_paise), 0) AS c,
                      COALESCE(SUM(entry_count), 0) AS n, COALESCE(SUM(cash_sales_paise), 0) AS cash
               FROM daily_summaries WHERE shop_id = ? AND day >= ?""", (shop_id, start)).fetchone()
        return {"credit_sales_paise": row["s"], "cash_sales_paise": row["cash"],
                "total_sales_paise": row["s"] + row["cash"],
                "payments_paise": row["p"], "costed_sales_paise": row["cs"],
                "estimated_cost_paise": row["c"], "entry_count": row["n"]}

    balances = conn.execute(
        """SELECT COALESCE(SUM(CASE WHEN balance_paise > 0 THEN balance_paise END), 0) AS due,
                  COALESCE(SUM(CASE WHEN balance_paise < 0 THEN -balance_paise END), 0) AS adv,
                  COUNT(CASE WHEN balance_paise > 0 THEN 1 END) AS debtors,
                  COUNT(CASE WHEN is_deleted = 0 THEN 1 END) AS active
           FROM customers WHERE shop_id = ?""", (shop_id,)).fetchone()
    month = window(month_start)
    top_items = [dict(r) for r in conn.execute(
        """SELECT i.id AS item_id, i.name, i.unit, s.quantity_milli, s.sales_paise FROM item_stats s
           JOIN items i ON i.id = s.item_id AND i.shop_id = s.shop_id
           WHERE s.shop_id = ? AND s.sales_paise > 0 ORDER BY s.sales_paise DESC LIMIT 5""", (shop_id,))]
    return {
        "today": window(today),
        "last_7_days": window(week_start),
        "last_30_days": month,
        "total_outstanding_paise": balances["due"],
        "total_advance_paise": balances["adv"],
        "customers_with_dues": balances["debtors"],
        "active_customers": balances["active"],
        "aging": aging_buckets(conn, shop_id),
        "top_overdue_customers": top_overdue_customers(conn, shop_id),
        "margin_on_sales": {
            "label": "Margin on Sales",
            "period_days": 30,
            "costed_sales_paise": month["costed_sales_paise"],
            "estimated_cost_paise": month["estimated_cost_paise"],
            "margin_paise": month["costed_sales_paise"] - month["estimated_cost_paise"],
            "note": "Cash and udhaar sales of items with a saved cost price. "
                    "Udhaar is unpaid credit, so this is not cash profit.",
        },
        "top_items": top_items,
    }
