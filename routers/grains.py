"""Endpoints de preços de grãos e alertas."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from auth import get_current_user
from database import db
from services.conab import fetch_prices, get_price_history

router = APIRouter(prefix="/api/grains", tags=["grains"])


class AlertCreate(BaseModel):
    crop_id: str
    target_price: float
    direction: str  # "above" | "below"
    phone: str


class PriceManual(BaseModel):
    crop_id: str
    price_per_sack: float
    state: str = "MT"


@router.get("/prices")
async def get_prices():
    """Preços CONAB — globais, sem filtro de tenant."""
    with db() as conn:
        rows = conn.execute(
            """SELECT gp.crop_id, c.name, gp.price_per_sack, gp.state, gp.reference_date
               FROM grain_prices gp
               JOIN crops c ON c.id = gp.crop_id
               WHERE gp.id IN (
                   SELECT MAX(id) FROM grain_prices GROUP BY crop_id
               )"""
        ).fetchall()
    return [dict(r) for r in rows]


@router.post("/prices/refresh")
async def refresh_prices(state: str = "MT", user: dict = Depends(get_current_user)):
    prices = await fetch_prices(state)
    return {"updated": prices}


@router.post("/prices/manual")
async def add_manual_price(body: PriceManual, user: dict = Depends(get_current_user)):
    from datetime import date
    with db() as conn:
        conn.execute(
            """INSERT INTO grain_prices (crop_id, price_per_sack, state, reference_date, source)
               VALUES (?,?,?,?,'MANUAL')""",
            (body.crop_id, body.price_per_sack, body.state, date.today().isoformat()),
        )
    return {"ok": True}


@router.get("/history/{crop_id}")
async def price_history(crop_id: str, days: int = 30):
    history = await get_price_history(crop_id, days)
    return history


@router.get("/crops")
async def list_crops():
    with db() as conn:
        rows = conn.execute("SELECT * FROM crops").fetchall()
    return [dict(r) for r in rows]


@router.get("/alerts")
async def list_alerts(user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    with db() as conn:
        rows = conn.execute(
            "SELECT * FROM price_alerts WHERE active=1 AND tenant_id=? ORDER BY id DESC",
            (tid,),
        ).fetchall()
    return [dict(r) for r in rows]


@router.post("/alerts")
async def create_alert(body: AlertCreate, user: dict = Depends(get_current_user)):
    if body.direction not in ("above", "below"):
        raise HTTPException(400, "direction deve ser 'above' ou 'below'")
    tid = user["tenant_id"]
    with db() as conn:
        cur = conn.execute(
            """INSERT INTO price_alerts (tenant_id, crop_id, target_price, direction, phone)
               VALUES (?,?,?,?,?)""",
            (tid, body.crop_id, body.target_price, body.direction, body.phone),
        )
    return {"id": cur.lastrowid}


@router.delete("/alerts/{alert_id}")
async def delete_alert(alert_id: int, user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    with db() as conn:
        conn.execute(
            "UPDATE price_alerts SET active=0 WHERE id=? AND tenant_id=?", (alert_id, tid)
        )
    return {"ok": True}
