"""Fictional demo shop. Balances are derived only from the backdated ledger rows below.

Phone numbers are the demo test series 9190000000NN (NN = customer position); never put a
real person's number here, because the app builds WhatsApp links from these values.
"""

import sqlite3
from datetime import timedelta
from decimal import Decimal

from app import auth, ledger_store, limits, timeutil
from app.money import line_amount, normalize_phone, to_milli

SHOP = {
    "name": "Lakshmi Kirana & General Store",
    "owner_name": "Suresh Kumar",
    "pin": "1234",
    "upi_id": "lakshmikirana@upi",
}

# name, aliases (romanized), unit, price/unit (paise), cost/unit (paise)
ITEMS = [
    ("Cheeni", "cheeni,chini,sugar,shakkar,sakkarai,sarkkarai", "kg", 4500, 4000),
    ("Atta", "atta,aata,flour,maavu,godhumai", "kg", 4000, 3400),
    ("Toor Dal", "toor,tur,tuvar,arhar,dal,daal,paruppu", "kg", 16000, 14000),
    ("Milk", "milk,doodh,dudh,paal", "l", 6000, 5400),
    ("Sunflower Oil", "sunflower,oil,tel,ennai", "l", None, None),  # no saved rate -> needs_amount demo
    ("Rice", "rice,chawal,chaval,basmati,arisi", "kg", 6000, 5200),
]

# Items that demonstrate stock tracking; all others stay untracked (NULL). Milk starts low.
DEMO_STOCK_MILLI = {"Cheeni": 25_000, "Milk": 4_000, "Rice": 15_000}

# Entries: ("sale", days_ago, rupees) | ("sale", days_ago, [(item, qty) | (item, qty, rupees)]) | ("pay", days_ago, rupees)
CUSTOMERS = [
    {"name": "Ramesh Gupta", "phone": "919000000001", "house": "B-12", "doorstep": True, "entries": [
        ("sale", 45, 800), ("pay", 40, 500), ("sale", 20, 615),
        ("sale", 3, [("Cheeni", "2"), ("Toor Dal", "1"), ("Atta", "3"), ("Milk", "0.5")]),
    ]},  # ₹1,315
    {"name": "Ramesh Yadav", "phone": None, "tag": "doodh", "doorstep": True, "entries": [
        ("sale", 35, [("Milk", "5")]), ("sale", 15, [("Milk", "6")]), ("pay", 10, 300), ("sale", 2, [("Milk", "4")]),
    ]},  # ₹600
    {"name": "Sunita Sharma", "phone": "919000000003", "house": "A-4", "entries": [
        ("sale", 50, 1200), ("pay", 25, 1200), ("sale", 5, 450),
    ]},
    {"name": "Mohammed Irfan", "phone": "919000000004", "entries": [("sale", 60, 2000), ("pay", 31, 1000)]},
    {"name": "Priya Nair", "phone": "919000000005", "entries": [
        ("sale", 12, 780), ("sale", 1, [("Sunflower Oil", "1", 220)]),
    ]},
    {"name": "Lakshmi Iyer", "phone": "919000000006", "tag": "school", "entries": [("sale", 33, 500), ("pay", 6, 500)]},
    {"name": "Arjun Singh", "phone": "919000000007", "entries": [("sale", 9, 1450), ("pay", 4, 450)]},
    {"name": "Fatima Begum", "phone": "919000000008", "house": "C-7", "doorstep": True, "entries": [
        ("sale", 40, 650), ("sale", 18, 350), ("pay", 7, 200),
    ]},
    {"name": "Karthik Raman", "phone": "919000000009", "entries": [
        ("sale", 2, [("Toor Dal", "1.5"), ("Cheeni", "1"), ("Atta", "1")]),
    ]},
    {"name": "Geeta Devi", "phone": "919000000010", "house": "D-3", "doorstep": True, "entries": [
        ("sale", 28, 900), ("pay", 14, 400),
    ]},
    {"name": "Vikram Patel", "phone": "919000000011", "entries": [("sale", 70, 1500), ("pay", 45, 500), ("pay", 22, 500)]},
    {"name": "Anjali Verma", "phone": "919000000012", "entries": [("sale", 3, 1200), ("pay", 1, 1500)]},  # ₹300 advance
]


def seed_demo_shop(connection: sqlite3.Connection) -> None:
    now = timeutil.now_utc()
    now_iso = timeutil.to_iso(now)
    shop_id = limits.DEFAULT_SHOP_ID
    connection.execute(
        "INSERT INTO shops (id, name, owner_name, pin_hash, upi_id, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (shop_id, SHOP["name"], SHOP["owner_name"], auth.hash_pin(SHOP["pin"]), SHOP["upi_id"], now_iso),
    )
    items = {}
    for name, aliases, unit, price, cost in ITEMS:
        cursor = connection.execute(
            """INSERT INTO items (shop_id, name, aliases, unit, unit_price_paise, cost_price_paise)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (shop_id, name, aliases, unit, price, cost),
        )
        items[name] = {"id": cursor.lastrowid, "unit": unit, "price": price, "cost": cost}

    for spec in CUSTOMERS:
        created = timeutil.to_iso(now - timedelta(days=90))
        phone = normalize_phone(spec["phone"]) if spec.get("phone") else None
        cursor = connection.execute(
            """INSERT INTO customers (shop_id, name, phone, house, tag, is_doorstep, balance_paise, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?)""",
            (shop_id, spec["name"], phone, spec.get("house"), spec.get("tag"),
             int(spec.get("doorstep", False)), created, created),
        )
        customer_id = cursor.lastrowid
        for kind, days_ago, payload in spec["entries"]:
            when = now - timedelta(days=days_ago, hours=1)
            ledger_store.insert_group(connection, shop_id, customer_id, _seed_lines(kind, payload, items), when)

    for name, stock_milli in DEMO_STOCK_MILLI.items():
        connection.execute("UPDATE items SET stock_milli = ? WHERE id = ? AND shop_id = ?",
                           (stock_milli, items[name]["id"], shop_id))


def _seed_lines(kind: str, payload, items: dict) -> list[dict]:
    if kind == "pay":
        return [{"entry_type": "payment_received", "amount_paise": -payload * 100, "description": "Payment"}]
    if isinstance(payload, int):
        return [{"entry_type": "credit_sale", "amount_paise": payload * 100, "description": "Saman"}]
    lines = []
    for spec in payload:
        name, qty_text = spec[0], spec[1]
        item = items[name]
        quantity_milli = to_milli(Decimal(qty_text))
        amount = spec[2] * 100 if len(spec) > 2 else line_amount(item["price"], quantity_milli)
        cost = line_amount(item["cost"], quantity_milli) if item["cost"] is not None else None
        lines.append({
            "entry_type": "credit_sale",
            "amount_paise": amount,
            "item_id": item["id"],
            "quantity_milli": quantity_milli,
            "estimated_cost_paise": cost,
            "description": f"{qty_text} {item['unit']} {name}",
        })
    return lines
