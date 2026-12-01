"""Armazém: entradas e saídas de grãos."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import Optional

from auth import get_current_user
from database import db

router = APIRouter(prefix="/api/warehouse", tags=["warehouse"])


class EntryCreate(BaseModel):
    crop_id: str
    harvest_id: Optional[int] = None
    quantity_sacks: float
    moisture_pct: Optional[float] = None
    impurities_pct: Optional[float] = None
    origin: Optional[str] = None
    entry_date: str
    notes: Optional[str] = None


class ExitCreate(BaseModel):
    crop_id: str
    harvest_id: Optional[int] = None
    quantity_sacks: float
    price_per_sack: Optional[float] = None
    buyer: Optional[str] = None
    exit_date: str
    notes: Optional[str] = None


@router.get("/stock")
async def get_stock(user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    with db() as conn:
        rows = conn.execute(
            """SELECT
                 c.id AS crop_id,
                 c.name,
                 COALESCE(e.total_entradas, 0) AS total_entradas,
                 COALESCE(x.total_saidas, 0) AS total_saidas,
                 COALESCE(e.total_entradas, 0) - COALESCE(x.total_saidas, 0) AS estoque_sacas,
                 (
                   SELECT price_per_sack FROM grain_prices gp
                   WHERE gp.crop_id = c.id
                   ORDER BY reference_date DESC, id DESC LIMIT 1
                 ) AS preco_atual
               FROM crops c
               LEFT JOIN (
                 SELECT crop_id, SUM(quantity_sacks) AS total_entradas
                 FROM warehouse_entries WHERE tenant_id=? GROUP BY crop_id
               ) e ON e.crop_id = c.id
               LEFT JOIN (
                 SELECT crop_id, SUM(quantity_sacks) AS total_saidas
                 FROM warehouse_exits WHERE tenant_id=? GROUP BY crop_id
               ) x ON x.crop_id = c.id
               ORDER BY c.id""",
            (tid, tid),
        ).fetchall()

    result = []
    for r in rows:
        d = dict(r)
        if d["preco_atual"] and d["estoque_sacas"] > 0:
            d["valor_estoque"] = round(d["estoque_sacas"] * d["preco_atual"], 2)
        else:
            d["valor_estoque"] = 0.0
        result.append(d)
    return result


@router.get("/entries")
async def list_entries(
    crop_id: Optional[str] = None,
    limit: int = 50,
    user: dict = Depends(get_current_user),
):
    tid = user["tenant_id"]
    with db() as conn:
        if crop_id:
            rows = conn.execute(
                """SELECT we.*, c.name as crop_name FROM warehouse_entries we
                   JOIN crops c ON c.id = we.crop_id
                   WHERE we.tenant_id=? AND we.crop_id=?
                   ORDER BY we.entry_date DESC LIMIT ?""",
                (tid, crop_id, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                """SELECT we.*, c.name as crop_name FROM warehouse_entries we
                   JOIN crops c ON c.id = we.crop_id
                   WHERE we.tenant_id=?
                   ORDER BY we.entry_date DESC LIMIT ?""",
                (tid, limit),
            ).fetchall()
    return [dict(r) for r in rows]


@router.post("/entries")
async def add_entry(body: EntryCreate, user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    with db() as conn:
        cur = conn.execute(
            """INSERT INTO warehouse_entries
               (tenant_id, crop_id, harvest_id, quantity_sacks, moisture_pct, impurities_pct,
                origin, entry_date, notes)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (tid, body.crop_id, body.harvest_id, body.quantity_sacks,
             body.moisture_pct, body.impurities_pct,
             body.origin, body.entry_date, body.notes),
        )
    return {"id": cur.lastrowid}


@router.get("/exits")
async def list_exits(
    crop_id: Optional[str] = None,
    limit: int = 50,
    user: dict = Depends(get_current_user),
):
    tid = user["tenant_id"]
    with db() as conn:
        if crop_id:
            rows = conn.execute(
                """SELECT wx.*, c.name as crop_name FROM warehouse_exits wx
                   JOIN crops c ON c.id = wx.crop_id
                   WHERE wx.tenant_id=? AND wx.crop_id=?
                   ORDER BY wx.exit_date DESC LIMIT ?""",
                (tid, crop_id, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                """SELECT wx.*, c.name as crop_name FROM warehouse_exits wx
                   JOIN crops c ON c.id = wx.crop_id
                   WHERE wx.tenant_id=?
                   ORDER BY wx.exit_date DESC LIMIT ?""",
                (tid, limit),
            ).fetchall()
    return [dict(r) for r in rows]


@router.post("/exits")
async def add_exit(body: ExitCreate, user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    with db() as conn:
        stock = _get_stock_for(conn, body.crop_id, tid)
        if body.quantity_sacks > stock:
            raise HTTPException(
                400,
                f"Estoque insuficiente: {stock:.1f} sc disponíveis, tentou sair {body.quantity_sacks:.1f} sc",
            )
        cur = conn.execute(
            """INSERT INTO warehouse_exits
               (tenant_id, crop_id, harvest_id, quantity_sacks, price_per_sack,
                buyer, exit_date, notes)
               VALUES (?,?,?,?,?,?,?,?)""",
            (tid, body.crop_id, body.harvest_id, body.quantity_sacks,
             body.price_per_sack, body.buyer, body.exit_date, body.notes),
        )
    return {"id": cur.lastrowid}


def _get_stock_for(conn, crop_id: str, tenant_id: int) -> float:
    row = conn.execute(
        """SELECT
             (SELECT COALESCE(SUM(quantity_sacks),0) FROM warehouse_entries WHERE crop_id=? AND tenant_id=?)
             -
             (SELECT COALESCE(SUM(quantity_sacks),0) FROM warehouse_exits WHERE crop_id=? AND tenant_id=?)""",
        (crop_id, tenant_id, crop_id, tenant_id),
    ).fetchone()
    return row[0] or 0.0
