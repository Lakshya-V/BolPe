from fastapi import APIRouter, Depends, HTTPException, Query

from app import database, ledger_service, offers, reply_audio, stock, timeutil, voice_pipeline
from app.auth import current_shop_id, require_shop_pin
from app.money import format_rupees, normalize_phone
from app.schemas import CustomerCreate, CustomerUpdate, ItemUpdate, OfferRequest

router = APIRouter(tags=["customers"])


def _phone(raw: str | None) -> str | None:
    if raw is None or not raw.strip():
        return None
    try:
        return normalize_phone(raw)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


def _require(conn, shop_id: int, customer_id: int) -> dict:
    customer = ledger_service.get_customer(conn, shop_id, customer_id)
    if customer is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    return customer


@router.get("/api/customers")
def list_customers(
    q: str | None = Query(default=None, max_length=60),
    doorstep: bool | None = None,
    shop_id: int = Depends(current_shop_id),
) -> list[dict]:
    sql = "SELECT * FROM customers WHERE shop_id = ? AND is_deleted = 0"
    params: list = [shop_id]
    if doorstep is not None:
        sql += " AND is_doorstep = ?"
        params.append(int(doorstep))
    sql += " ORDER BY name, id"
    with database.connect() as conn:
        rows = [dict(r) for r in conn.execute(sql, params)]
    if q and q.strip():
        rows = [r for r in rows if _matches(r, q)]
    return [ledger_service.customer_view(r) for r in rows]


def _compact(text: str) -> str:
    return "".join(ch for ch in text.lower() if ch.isalnum())


def _matches(customer: dict, query: str) -> bool:
    """Match name / house / tag by raw text, or by romanized Devanagari/Tamil words."""
    haystack = " ".join(filter(None, [customer["name"], customer.get("house"), customer.get("tag")])).lower()
    raw = query.strip().lower()
    if raw in haystack or (_compact(raw) and _compact(raw) in _compact(haystack)):
        return True
    terms = [t for t in voice_pipeline.romanize(query) if t.isascii() and len(t) >= 2]
    return bool(terms) and all(t in haystack for t in terms)


@router.post("/api/customers", status_code=201)
def create_customer(body: CustomerCreate, shop_id: int = Depends(current_shop_id)) -> dict:
    now = timeutil.to_iso(timeutil.now_utc())
    with database.connect() as conn, database.write_tx(conn):
        customer_id = conn.execute(
            """INSERT INTO customers (shop_id, name, phone, house, tag, is_doorstep, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (shop_id, body.name, _phone(body.phone), body.house or None, body.tag or None,
             int(body.is_doorstep), now, now),
        ).lastrowid
        return ledger_service.customer_view(_require(conn, shop_id, customer_id))


@router.get("/api/customers/{customer_id}")
def customer_detail(customer_id: int, shop_id: int = Depends(current_shop_id)) -> dict:
    with database.connect() as conn:
        customer = _require(conn, shop_id, customer_id)
        entries = [dict(r) for r in conn.execute(
            """SELECT id, group_id, entry_type, amount_paise, item_id, quantity_milli, description,
                      reversal_of_id, created_at
               FROM ledger_entries WHERE shop_id = ? AND customer_id = ?
               ORDER BY created_at DESC, id DESC LIMIT 100""", (shop_id, customer_id))]
        return {**ledger_service.customer_view(customer), "entries": entries,
                "aging": ledger_service.aging_buckets(conn, shop_id, customer_id)}


@router.patch("/api/customers/{customer_id}")
def update_customer(customer_id: int, body: CustomerUpdate, shop_id: int = Depends(current_shop_id)) -> dict:
    fields = body.model_dump(exclude_unset=True)
    if "name" in fields and fields["name"] is None:
        raise HTTPException(status_code=422, detail="Name cannot be empty")
    if "phone" in fields:
        fields["phone"] = _phone(fields["phone"])
    if "is_doorstep" in fields:
        fields["is_doorstep"] = int(bool(fields["is_doorstep"]))
    allowed = ("name", "phone", "house", "tag", "is_doorstep")
    with database.connect() as conn, database.write_tx(conn):
        _require(conn, shop_id, customer_id)
        for column in allowed:  # fixed column names; values are parameterized
            if column in fields:
                conn.execute(
                    f"UPDATE customers SET {column} = ?, updated_at = ? WHERE id = ? AND shop_id = ?",
                    (fields[column], timeutil.to_iso(timeutil.now_utc()), customer_id, shop_id),
                )
        return ledger_service.customer_view(_require(conn, shop_id, customer_id))


@router.delete("/api/customers/{customer_id}")
def anonymize_customer(
    customer_id: int,
    confirm: bool = False,
    shop_id: int = Depends(require_shop_pin),
) -> dict:
    """Soft-delete: keep ledger history and foreign keys, scrub personal data."""
    with database.connect() as conn, database.write_tx(conn):
        customer = _require(conn, shop_id, customer_id)
        warning = None
        if customer["balance_paise"] != 0:
            warning = f"{customer['name']} ka balance {format_rupees(customer['balance_paise'])} hai."
            if not confirm:
                raise HTTPException(status_code=409, detail={"code": "balance_not_zero", "warning": warning})
        ledger_service.scrub_customer_drafts(conn, shop_id, customer)  # needs the original name/phone
        conn.execute(
            """UPDATE customers SET name = 'Deleted Customer', phone = NULL, house = NULL, tag = NULL,
                      is_doorstep = 0, is_deleted = 1, updated_at = ?
               WHERE id = ? AND shop_id = ?""",
            (timeutil.to_iso(timeutil.now_utc()), customer_id, shop_id),
        )
    reply_audio.clear()  # spoken replies may have named this customer
    return {"id": customer_id, "anonymized": True, "warning": warning}


@router.get("/api/customers/{customer_id}/reminder")
def reminder(customer_id: int, shop_id: int = Depends(current_shop_id)) -> dict:
    with database.connect() as conn:
        result = ledger_service.build_reminder(conn, shop_id, _require(conn, shop_id, customer_id))
    if result["wa_link"] is None:
        raise HTTPException(status_code=409, detail=result["error"])
    return result


@router.post("/api/customers/{customer_id}/reminder/sent")
def mark_reminder_sent(customer_id: int, shop_id: int = Depends(current_shop_id)) -> dict:
    now = timeutil.to_iso(timeutil.now_utc())
    with database.connect() as conn, database.write_tx(conn):
        _require(conn, shop_id, customer_id)
        conn.execute("UPDATE customers SET last_reminded_at = ? WHERE id = ? AND shop_id = ?",
                     (now, customer_id, shop_id))
        return ledger_service.customer_view(_require(conn, shop_id, customer_id))


@router.post("/api/customers/offer-links")
def offer_links(body: OfferRequest, shop_id: int = Depends(current_shop_id)) -> dict:
    """WhatsApp links for active customers with a phone. Builds links only; sends nothing."""
    with database.connect() as conn:
        result = offers.offer_links(conn, shop_id, **body.model_dump())
    return {**result, "mock_mode": not voice_pipeline.live_voice_enabled()}


@router.get("/api/items")
def list_items(shop_id: int = Depends(current_shop_id)) -> list[dict]:
    with database.connect() as conn:
        return stock.list_items(conn, shop_id)


@router.patch("/api/items/{item_id}")
def update_item(item_id: int, body: ItemUpdate, shop_id: int = Depends(current_shop_id)) -> dict:
    fields = body.model_dump(exclude_unset=True)
    with database.connect() as conn, database.write_tx(conn):
        stock.get_item(conn, shop_id, item_id)  # 404 if it is not this shop's item
        for column in ("unit_price_paise", "cost_price_paise", "low_stock_threshold_milli"):
            if column in fields:  # fixed column names; values are parameterized
                conn.execute(f"UPDATE items SET {column} = ? WHERE id = ? AND shop_id = ?",
                             (fields[column], item_id, shop_id))
        if "stock_milli" in fields:
            stock.set_stock(conn, shop_id, item_id, fields["stock_milli"])
        if "add_stock_milli" in fields:
            stock.add_stock(conn, shop_id, item_id, fields["add_stock_milli"])
        return stock.get_item(conn, shop_id, item_id)
