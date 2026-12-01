"""Endpoint de resumo para o dashboard principal."""

from fastapi import APIRouter, Depends

from auth import get_current_user
from database import db

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


@router.get("/summary")
async def summary(user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    with db() as conn:
        # Preços CONAB — globais (compartilhados entre todos os tenants)
        prices = conn.execute(
            """SELECT c.id as crop_id, c.name,
                      gp.price_per_sack, gp.reference_date, gp.state, gp.source
               FROM crops c
               LEFT JOIN grain_prices gp ON gp.crop_id = c.id
                 AND gp.id = (SELECT MAX(id) FROM grain_prices WHERE crop_id = c.id)
               ORDER BY c.id"""
        ).fetchall()

        stock = conn.execute(
            """SELECT c.name,
                 COALESCE(e.total_entradas,0) - COALESCE(x.total_saidas,0) AS sacas,
                 (SELECT price_per_sack FROM grain_prices gp WHERE gp.crop_id=c.id
                  ORDER BY reference_date DESC LIMIT 1) AS preco
               FROM crops c
               LEFT JOIN (
                 SELECT crop_id, SUM(quantity_sacks) AS total_entradas
                 FROM warehouse_entries WHERE tenant_id=? GROUP BY crop_id
               ) e ON e.crop_id=c.id
               LEFT JOIN (
                 SELECT crop_id, SUM(quantity_sacks) AS total_saidas
                 FROM warehouse_exits WHERE tenant_id=? GROUP BY crop_id
               ) x ON x.crop_id=c.id
               ORDER BY c.id""",
            (tid, tid),
        ).fetchall()

        docs_pending = conn.execute(
            "SELECT COUNT(*) FROM documents WHERE processed=0 AND tenant_id=?", (tid,)
        ).fetchone()[0]

        upcoming = conn.execute(
            """SELECT COUNT(*) FROM credit_installments ci
               JOIN credits c ON c.id=ci.credit_id
               WHERE ci.paid=0 AND c.tenant_id=?
                 AND ci.due_date <= date('now','localtime','+7 days')""",
            (tid,),
        ).fetchone()[0]

        active_harvests = conn.execute(
            "SELECT COUNT(*) FROM harvests WHERE status='em_andamento' AND tenant_id=?",
            (tid,),
        ).fetchone()[0]

        total_costs_year = conn.execute(
            """SELECT COALESCE(SUM(total_value),0) FROM production_costs
               WHERE strftime('%Y',cost_date)=strftime('%Y','now') AND tenant_id=?""",
            (tid,),
        ).fetchone()[0]

        recent_entries = conn.execute(
            """SELECT 'entrada' as tipo, c.name as cultura, we.quantity_sacks as sacas,
                      we.entry_date as data, we.origin as contraparte
               FROM warehouse_entries we JOIN crops c ON c.id=we.crop_id
               WHERE we.tenant_id=?
               ORDER BY we.id DESC LIMIT 5""",
            (tid,),
        ).fetchall()

        recent_exits = conn.execute(
            """SELECT 'saida' as tipo, c.name as cultura, wx.quantity_sacks as sacas,
                      wx.exit_date as data, wx.buyer as contraparte,
                      wx.price_per_sack
               FROM warehouse_exits wx JOIN crops c ON c.id=wx.crop_id
               WHERE wx.tenant_id=?
               ORDER BY wx.id DESC LIMIT 5""",
            (tid,),
        ).fetchall()

    total_stock_value = sum(
        (r["sacas"] or 0) * (r["preco"] or 0) for r in stock if r["sacas"] and r["preco"]
    )

    return {
        "prices": [dict(p) for p in prices],
        "stock": [dict(s) for s in stock],
        "total_stock_value": round(total_stock_value, 2),
        "docs_pending": docs_pending,
        "upcoming_payments_7d": upcoming,
        "active_harvests": active_harvests,
        "total_costs_year": round(total_costs_year, 2),
        "recent_transactions": sorted(
            [dict(r) for r in list(recent_entries) + list(recent_exits)],
            key=lambda x: x["data"],
            reverse=True,
        )[:8],
    }
