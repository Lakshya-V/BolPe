from fastapi import APIRouter, Depends

from app import database, ledger_service
from app.auth import current_shop_id

router = APIRouter(prefix="/api/analytics", tags=["analytics"])


@router.get("/summary")
def summary(shop_id: int = Depends(current_shop_id)) -> dict:
    """Shop metrics only — never API cost or accuracy telemetry."""
    with database.connect() as conn:
        return ledger_service.analytics_summary(conn, shop_id)
