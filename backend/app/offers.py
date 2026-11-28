"""Festival / discount / new-stock WhatsApp offers.

BolPe only builds `wa.me` links; the shopkeeper opens and sends each one. Messages contain
only what the shopkeeper supplied: no discount or product is ever invented.
"""

import re
import sqlite3
from urllib.parse import quote

TEMPLATES = ("festival", "weekend", "new_stock", "item")
_PERCENT_ONLY = re.compile(r"(\d{1,2})\s*%(?:\s*(?:off|discount))?", re.IGNORECASE)
# The fictional numbers used by the demo seed (see app/seed.py).
_TEST_PHONE = re.compile(r"^9190000000(0[1-9]|1[0-2])$")


def is_test_phone(phone: str) -> bool:
    return bool(_TEST_PHONE.fullmatch(phone))


def clean_text(value: str | None) -> str | None:
    """Single-line, printable user text for a message."""
    if value is None:
        return None
    text = " ".join("".join(ch if ch.isprintable() else " " for ch in value).split())
    return text or None


def _discount_phrase(discount_text: str | None, discount_percent: int | None, english: bool) -> str | None:
    """The shopkeeper's own words; a bare percentage is completed ("10%" -> "10% discount")."""
    word = "off" if english else "discount"
    text = clean_text(discount_text)
    if text:
        percent = _PERCENT_ONLY.fullmatch(text)
        return f"{percent.group(1)}% {word}" if percent else text
    return f"{discount_percent}% {word}" if discount_percent else None


def build_message(shop_name: str, customer_name: str, *, template: str, occasion: str | None,
                  discount_percent: int | None, item_name: str | None, language: str,
                  discount_text: str | None = None) -> str:
    occasion, item_name = clean_text(occasion), clean_text(item_name)
    english = language == "en-IN"
    deal = _discount_phrase(discount_text, discount_percent, english)

    if english:
        offer = deal or "a special offer"
        target = f"{offer} on {item_name}" if item_name else offer
        if template == "festival":
            body = f"{'Happy ' + occasion if occasion else 'Season’s greetings'}! {shop_name} has {target} for you."
        elif template == "weekend":
            body = f"This weekend {shop_name} has {target}."
        elif template == "item":
            body = f"{shop_name} has {target}."
        else:
            body = f"{item_name or 'New stock'} has arrived at {shop_name}."
            if deal:
                body += f" Get {deal}."
        return f"Hello {customer_name}! {body} Please visit us."

    offer = deal or "khaas offer"
    target = f"{item_name} par {offer}" if item_name else offer
    if template == "festival":
        body = f"{occasion or 'Tyohaar'} ki shubhkamnayein! {shop_name} mein {target} chal raha hai."
    elif template == "weekend":
        body = f"Is weekend {shop_name} mein {target} hai."
    elif template == "item":
        body = f"{shop_name} mein {target} chal raha hai."
    else:
        body = f"{shop_name} mein {item_name or 'naya saman'} aa gaya hai."
        if deal:
            body += f" Saath mein {deal}."
    return f"Namaste {customer_name} ji! {body} Zaroor aaiye."


def offer_links(conn: sqlite3.Connection, shop_id: int, **offer) -> dict:
    shop_name = conn.execute("SELECT name FROM shops WHERE id = ?", (shop_id,)).fetchone()["name"]
    rows = conn.execute(
        "SELECT id, name, phone FROM customers WHERE shop_id = ? AND is_deleted = 0 ORDER BY name, id",
        (shop_id,)).fetchall()
    recipients = []
    for row in rows:
        digits = re.sub(r"\D", "", row["phone"] or "")
        if not digits:
            continue
        message = build_message(shop_name, row["name"], **offer)
        recipients.append({
            "customer_id": row["id"], "name": row["name"], "phone": digits, "message": message,
            "wa_link": f"https://wa.me/{digits}?text={quote(message, safe='')}",
            "is_test_number": is_test_phone(digits),
        })
    return {"recipients": recipients, "skipped_no_phone": len(rows) - len(recipients)}
