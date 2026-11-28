from fastapi import APIRouter, Depends, Query

from app import database, ledger_service
from app.auth import current_shop_id
from app.schemas import CancelRequest, CashDraftRequest, CommitRequest

router = APIRouter(prefix="/api/ledger", tags=["ledger"])


@router.get("")
def list_entries(
    customer_id: int | None = Query(default=None, gt=0),
    limit: int = Query(default=50, ge=1, le=200),
    shop_id: int = Depends(current_shop_id),
) -> list[dict]:
    sql = """SELECT le.id, le.group_id, le.customer_id, COALESCE(c.name, 'Cash Sale') AS customer_name,
                    le.entry_type, le.amount_paise,
                    le.item_id, i.name AS item_name, le.quantity_milli, le.description, le.reversal_of_id, le.created_at
             FROM ledger_entries le
             LEFT JOIN customers c ON c.id = le.customer_id AND c.shop_id = le.shop_id
             LEFT JOIN items i ON i.id = le.item_id AND i.shop_id = le.shop_id
             WHERE le.shop_id = ?"""
    params: list = [shop_id]
    if customer_id is not None:
        sql += " AND le.customer_id = ?"
        params.append(customer_id)
    sql += " ORDER BY le.created_at DESC, le.id DESC LIMIT ?"
    params.append(limit)
    with database.connect() as conn:
        return [dict(r) for r in conn.execute(sql, params)]


@router.post("/cash-draft")
def cash_draft(body: CashDraftRequest, shop_id: int = Depends(current_shop_id)) -> dict:
    """Preview a tapped-in cash sale; it is saved only by /commit."""
    with database.connect() as conn:
        return ledger_service.create_cash_draft(
            conn, shop_id, item_id=body.item_id, quantity_milli=body.quantity_milli,
            amount_paise=body.amount_paise)


@router.post("/commit")
def commit(body: CommitRequest, shop_id: int = Depends(current_shop_id)) -> dict:
    with database.connect() as conn:
        return ledger_service.commit(conn, shop_id, body.idempotency_key, body.acknowledge_advance)


@router.post("/cancel")
def cancel(body: CancelRequest, shop_id: int = Depends(current_shop_id)) -> dict:
    with database.connect() as conn:
        return ledger_service.cancel(conn, shop_id, body.idempotency_key)


@router.post("/undo/{group_id}")
def undo(group_id: str, shop_id: int = Depends(current_shop_id)) -> dict:
    with database.connect() as conn:
        return ledger_service.undo(conn, shop_id, group_id)
