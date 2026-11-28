"""Festival / discount / new-stock WhatsApp offers.

BolPe only builds `wa.me` links; the shopkeeper opens and sends each one. Messages contain
only what the shopkeeper supplied: no discount or product is ever invented.
"""

import re
import sqlite3
from urllib.parse import quote

TEMPLATES = ("festival", "weekend", "new_stock")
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


def build_message(shop_name: str, customer_name: str, *, template: str, occasion: str | None,
                  discount_percent: int | None, item_name: str | None, language: str) -> str:
    occasion, item_name = clean_text(occasion), clean_text(item_name)
    if language == "en-IN":
        deal = f"{discount_percent}% off" if discount_percent else "a special offer"
        if template == "festival":
            body = f"{'Happy ' + occasion if occasion else 'Season’s greetings'}! {shop_name} has {deal} for you."
        elif template == "weekend":
            body = f"This weekend {shop_name} has {deal}."
        else:
            body = f"{item_name or 'New stock'} has arrived at {shop_name}."
            if discount_percent:
                body += f" Get {discount_percent}% off."
        return f"Hello {customer_name}! {body} Please visit us."

    deal = f"{discount_percent}% discount" if discount_percent else "khaas offer"
    if template == "festival":
        body = f"{occasion or 'Tyohaar'} ki shubhkamnayein! {shop_name} mein {deal} chal raha hai."
    elif template == "weekend":
        body = f"Is weekend {shop_name} mein {deal} hai."
    else:
        body = f"{shop_name} mein {item_name or 'naya saman'} aa gaya hai."
        if discount_percent:
            body += f" Saath mein {discount_percent}% discount."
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
