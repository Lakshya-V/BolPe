import csv
import io

from fastapi import APIRouter, Depends
from fastapi.responses import Response

from app import database, ledger_service, metrics, reply_audio, voice_pipeline
from app.auth import current_shop_id, hash_pin, require_shop_pin
from app.limits import DEMO_BADGE
from app.money import rupees_plain
from app.schemas import PinChange, ProfileUpdate, UpiUpdate, VoiceSettings

router = APIRouter(tags=["settings"])


@router.get("/api/settings")
def get_settings(shop_id: int = Depends(current_shop_id)) -> dict:
    with database.connect() as conn:
        shop = conn.execute("SELECT name, owner_name, upi_id FROM shops WHERE id = ?", (shop_id,)).fetchone()
        prefs = ledger_service.voice_preferences(conn, shop_id)
    live = voice_pipeline.live_voice_enabled()
    return {"shop_name": shop["name"], "owner_name": shop["owner_name"], "upi_id": shop["upi_id"],
            "pin_display": "••••", "voice_mode": "live" if live else "demo",
            "demo_badge": None if live else DEMO_BADGE, **prefs}


@router.patch("/api/settings/voice")
def update_voice(body: VoiceSettings, shop_id: int = Depends(current_shop_id)) -> dict:
    """Voice preferences are not sensitive, so no PIN (they can also be changed by voice)."""
    with database.connect() as conn:
        return ledger_service.update_voice_settings(conn, shop_id, body.model_dump(exclude_none=True))


@router.post("/api/settings/reset-demo")
def reset_demo(shop_id: int = Depends(require_shop_pin)) -> dict:
    """Irreversibly delete customers, ledger and rollups so a new shop can start empty."""
    with database.connect() as conn:
        result = ledger_service.reset_shop_data(conn, shop_id)
    reply_audio.clear()  # cached replies can contain the deleted customers' names and balances
    return result


@router.post("/api/settings/verify-pin")
def verify_pin(_shop_id: int = Depends(require_shop_pin)) -> dict:
    return {"ok": True}


@router.put("/api/settings/pin")
def change_pin(body: PinChange, shop_id: int = Depends(require_shop_pin)) -> dict:
    with database.connect() as conn, database.write_tx(conn):
        conn.execute(
            "UPDATE shops SET pin_hash = ?, failed_pin_attempts = 0, pin_locked_until = NULL WHERE id = ?",
            (hash_pin(body.new_pin), shop_id),
        )
    return {"ok": True}


@router.put("/api/settings/profile")
def update_profile(body: ProfileUpdate, shop_id: int = Depends(require_shop_pin)) -> dict:
    with database.connect() as conn, database.write_tx(conn):
        conn.execute("UPDATE shops SET name = ?, owner_name = ? WHERE id = ?",
                     (body.shop_name, body.owner_name, shop_id))
    return {"shop_name": body.shop_name, "owner_name": body.owner_name}


@router.put("/api/settings/upi")
def update_upi(body: UpiUpdate, shop_id: int = Depends(require_shop_pin)) -> dict:
    with database.connect() as conn, database.write_tx(conn):
        conn.execute("UPDATE shops SET upi_id = ? WHERE id = ?", (body.upi_id, shop_id))
    return {"upi_id": body.upi_id}


def _cell(value) -> str:
    """Neutralise spreadsheet formula injection in text cells."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


@router.get("/api/export/csv")
def export_csv(shop_id: int = Depends(require_shop_pin)) -> Response:
    with database.connect() as conn:
        rows = conn.execute(
            """SELECT le.id, le.created_at, le.group_id, le.customer_id,
                      COALESCE(c.name, 'Cash Sale') AS customer_name, le.entry_type,
                      le.amount_paise, i.name AS item_name, le.quantity_milli, le.description, le.reversal_of_id
               FROM ledger_entries le
               LEFT JOIN customers c ON c.id = le.customer_id AND c.shop_id = le.shop_id
               LEFT JOIN items i ON i.id = le.item_id AND i.shop_id = le.shop_id
               WHERE le.shop_id = ? ORDER BY le.created_at, le.id""", (shop_id,)).fetchall()
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["entry_id", "created_at", "group_id", "customer_id", "customer_name", "entry_type",
                     "amount_rupees", "item", "quantity_milli", "description", "reversal_of_id"])
    for r in rows:
        writer.writerow([r["id"], r["created_at"], r["group_id"], r["customer_id"] or "",
                         _cell(r["customer_name"]),
                         r["entry_type"], rupees_plain(r["amount_paise"]), _cell(r["item_name"]),
                         r["quantity_milli"] if r["quantity_milli"] is not None else "", _cell(r["description"]),
                         r["reversal_of_id"] or ""])
    return Response(
        content=buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="bolpe-ledger.csv"', "Cache-Control": "no-store"},
    )


@router.get("/api/metrics")
def get_metrics(_shop_id: int = Depends(require_shop_pin)) -> dict:
    return metrics.snapshot()
