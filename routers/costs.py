"""Custo de produção e safras."""

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from typing import Optional

from auth import get_current_user
from database import db

router = APIRouter(prefix="/api/costs", tags=["costs"])

CATEGORIES = ["sementes", "fertilizantes", "defensivos", "maquinario", "servicos", "financeiro", "outros"]


class HarvestCreate(BaseModel):
    crop_id: str
    field_name: Optional[str] = None
    area_ha: float
    year: int
    year_end: Optional[int] = None
    season: Optional[str] = None
    planned_sacks_ha: Optional[float] = None
    notes: Optional[str] = None
    property_id: Optional[int] = None


class CostCreate(BaseModel):
    harvest_id: int
    category: str
    description: str
    supplier: Optional[str] = None
    quantity: Optional[float] = None
    unit: Optional[str] = None
    unit_price: Optional[float] = None
    total_value: float
    cost_date: str
    notes: Optional[str] = None


@router.get("/harvests")
async def list_harvests(user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    with db() as conn:
        rows = conn.execute(
            """SELECT h.*, c.name as crop_name FROM harvests h
               JOIN crops c ON c.id = h.crop_id
               WHERE h.tenant_id=?
               ORDER BY h.year DESC, h.id DESC""",
            (tid,),
        ).fetchall()
    return [dict(r) for r in rows]


@router.post("/harvests")
async def create_harvest(body: HarvestCreate, user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    with db() as conn:
        cur = conn.execute(
            """INSERT INTO harvests
               (tenant_id, crop_id, field_name, area_ha, year, year_end, season, planned_sacks_ha, notes, property_id)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (tid, body.crop_id, body.field_name, body.area_ha, body.year, body.year_end,
             body.season, body.planned_sacks_ha, body.notes, body.property_id),
        )
    return {"id": cur.lastrowid}


@router.patch("/harvests/{harvest_id}")
async def update_harvest(
    harvest_id: int,
    actual_sacks_ha: Optional[float] = None,
    status: Optional[str] = None,
    user: dict = Depends(get_current_user),
):
    tid = user["tenant_id"]
    with db() as conn:
        if actual_sacks_ha is not None:
            conn.execute(
                "UPDATE harvests SET actual_sacks_ha=? WHERE id=? AND tenant_id=?",
                (actual_sacks_ha, harvest_id, tid),
            )
        if status is not None:
            conn.execute(
                "UPDATE harvests SET status=? WHERE id=? AND tenant_id=?",
                (status, harvest_id, tid),
            )
    return {"ok": True}


@router.get("/harvests/{harvest_id}/summary")
async def harvest_summary(harvest_id: int, user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    with db() as conn:
        harvest = conn.execute(
            "SELECT h.*, c.name as crop_name FROM harvests h JOIN crops c ON c.id=h.crop_id WHERE h.id=? AND h.tenant_id=?",
            (harvest_id, tid),
        ).fetchone()
        if not harvest:
            raise HTTPException(404, "Safra não encontrada")

        cost_rows = conn.execute(
            "SELECT category, SUM(total_value) as total FROM production_costs WHERE harvest_id=? AND tenant_id=? GROUP BY category",
            (harvest_id, tid),
        ).fetchall()

        price_row = conn.execute(
            "SELECT price_per_sack FROM grain_prices WHERE crop_id=? ORDER BY reference_date DESC LIMIT 1",
            (harvest["crop_id"],),
        ).fetchone()

    h = dict(harvest)
    costs_by_cat = {r["category"]: r["total"] for r in cost_rows}
    total_cost = sum(costs_by_cat.values())
    area = h["area_ha"] or 1
    current_price = price_row[0] if price_row else None

    actual_sacks = (h["actual_sacks_ha"] or 0) * area
    planned_sacks = (h["planned_sacks_ha"] or 0) * area

    breakeven_sacks = round(total_cost / current_price, 1) if current_price else None
    breakeven_sacks_ha = round(breakeven_sacks / area, 1) if breakeven_sacks else None

    margem = None
    if actual_sacks and current_price:
        receita = actual_sacks * current_price
        margem = round(receita - total_cost, 2)

    return {
        "harvest": h,
        "custo_total": round(total_cost, 2),
        "custo_por_ha": round(total_cost / area, 2) if area else 0,
        "custo_por_saca": round(total_cost / actual_sacks, 2) if actual_sacks else None,
        "preco_mercado_atual": current_price,
        "ponto_equilibrio_sacas": breakeven_sacks,
        "ponto_equilibrio_sacas_ha": breakeven_sacks_ha,
        "sacas_produzidas": round(actual_sacks, 1),
        "sacas_planejadas": round(planned_sacks, 1),
        "margem_estimada": margem,
        "custos_por_categoria": costs_by_cat,
    }


@router.get("/entries")
async def list_costs(harvest_id: Optional[int] = None, user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    with db() as conn:
        if harvest_id:
            rows = conn.execute(
                "SELECT * FROM production_costs WHERE harvest_id=? AND tenant_id=? ORDER BY cost_date DESC",
                (harvest_id, tid),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM production_costs WHERE tenant_id=? ORDER BY cost_date DESC LIMIT 100",
                (tid,),
            ).fetchall()
    return [dict(r) for r in rows]


@router.post("/entries")
async def add_cost(body: CostCreate, user: dict = Depends(get_current_user)):
    if body.category not in CATEGORIES:
        raise HTTPException(400, f"Categoria inválida. Use: {CATEGORIES}")
    tid = user["tenant_id"]
    with db() as conn:
        harvest = conn.execute(
            "SELECT id FROM harvests WHERE id=? AND tenant_id=?", (body.harvest_id, tid)
        ).fetchone()
        if not harvest:
            raise HTTPException(404, "Safra não encontrada")
        cur = conn.execute(
            """INSERT INTO production_costs
               (tenant_id, harvest_id, category, description, supplier, quantity, unit,
                unit_price, total_value, cost_date, notes)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (tid, body.harvest_id, body.category, body.description, body.supplier,
             body.quantity, body.unit, body.unit_price, body.total_value,
             body.cost_date, body.notes),
        )
    return {"id": cur.lastrowid}


@router.patch("/entries/{cost_id}")
async def update_cost(
    cost_id: int,
    description: Optional[str] = None,
    category: Optional[str] = None,
    total_value: Optional[float] = None,
    cost_date: Optional[str] = None,
    supplier: Optional[str] = None,
    user: dict = Depends(get_current_user),
):
    if category and category not in CATEGORIES:
        raise HTTPException(400, f"Categoria inválida. Use: {CATEGORIES}")
    tid = user["tenant_id"]
    with db() as conn:
        row = conn.execute(
            "SELECT id FROM production_costs WHERE id=? AND tenant_id=?", (cost_id, tid)
        ).fetchone()
        if not row:
            raise HTTPException(404, "Custo não encontrado")
        fields, vals = [], []
        for col, val in [("description", description), ("category", category),
                         ("total_value", total_value), ("cost_date", cost_date),
                         ("supplier", supplier)]:
            if val is not None:
                fields.append(f"{col}=?")
                vals.append(val)
        if fields:
            conn.execute(
                f"UPDATE production_costs SET {', '.join(fields)} WHERE id=? AND tenant_id=?",
                (*vals, cost_id, tid),
            )
    return {"ok": True}


@router.delete("/entries/{cost_id}")
async def delete_cost(cost_id: int, user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    with db() as conn:
        row = conn.execute(
            "SELECT id FROM production_costs WHERE id=? AND tenant_id=?", (cost_id, tid)
        ).fetchone()
        if not row:
            raise HTTPException(404, "Custo não encontrado")
        conn.execute(
            "UPDATE credit_installments SET production_cost_id=NULL, harvest_id=NULL WHERE production_cost_id=?",
            (cost_id,),
        )
        conn.execute("DELETE FROM production_costs WHERE id=? AND tenant_id=?", (cost_id, tid))
    return {"ok": True, "deleted_id": cost_id}


@router.get("/harvests/{harvest_id}/dre")
async def harvest_dre(harvest_id: int, user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    with db() as conn:
        harvest = conn.execute(
            "SELECT h.*, c.name as crop_name FROM harvests h JOIN crops c ON c.id=h.crop_id WHERE h.id=? AND h.tenant_id=?",
            (harvest_id, tid),
        ).fetchone()
        if not harvest:
            raise HTTPException(404, "Safra não encontrada")

        receita_row = conn.execute(
            """SELECT COALESCE(SUM(quantity_sacks * price_per_sack), 0) as total,
                      COALESCE(SUM(quantity_sacks), 0) as sacas
               FROM warehouse_exits WHERE harvest_id=? AND tenant_id=? AND price_per_sack IS NOT NULL""",
            (harvest_id, tid),
        ).fetchone()

        entrada_row = conn.execute(
            "SELECT COALESCE(SUM(quantity_sacks), 0) as sacas FROM warehouse_entries WHERE harvest_id=? AND tenant_id=?",
            (harvest_id, tid),
        ).fetchone()

        cost_rows = conn.execute(
            "SELECT category, COALESCE(SUM(total_value), 0) as total FROM production_costs WHERE harvest_id=? AND tenant_id=? GROUP BY category",
            (harvest_id, tid),
        ).fetchall()

        encargo_row = conn.execute(
            """SELECT COALESCE(SUM(ci.value), 0) as total
               FROM credit_installments ci
               JOIN credits c ON c.id = ci.credit_id
               WHERE c.harvest_id=? AND c.tenant_id=? AND ci.paid=1""",
            (harvest_id, tid),
        ).fetchone()

        preco_medio_row = conn.execute(
            "SELECT AVG(price_per_sack) as avg FROM warehouse_exits WHERE harvest_id=? AND tenant_id=? AND price_per_sack IS NOT NULL",
            (harvest_id, tid),
        ).fetchone()

    h = dict(harvest)
    receita_bruta = receita_row["total"] or 0.0
    sacas_vendidas = receita_row["sacas"] or 0.0
    sacas_produzidas = entrada_row["sacas"] or 0.0
    encargos = encargo_row["total"] or 0.0
    preco_medio = preco_medio_row["avg"] if preco_medio_row else None

    custos_por_cat = {r["category"]: round(r["total"], 2) for r in cost_rows}
    total_custos = sum(custos_por_cat.values())

    resultado_bruto = receita_bruta - total_custos
    resultado_liquido = resultado_bruto - encargos
    area = h["area_ha"] or 1.0

    return {
        "harvest": h,
        "receita_bruta": round(receita_bruta, 2),
        "sacas_vendidas": round(sacas_vendidas, 1),
        "sacas_produzidas": round(sacas_produzidas, 1),
        "preco_medio_venda": round(preco_medio, 2) if preco_medio else None,
        "custos_por_categoria": custos_por_cat,
        "total_custos": round(total_custos, 2),
        "resultado_bruto": round(resultado_bruto, 2),
        "encargos_financeiros": round(encargos, 2),
        "resultado_liquido": round(resultado_liquido, 2),
        "custo_por_saca": round(total_custos / sacas_produzidas, 2) if sacas_produzidas else None,
        "margem_pct": round((resultado_liquido / receita_bruta) * 100, 1) if receita_bruta else None,
        "custo_por_ha": round(total_custos / area, 2),
        "receita_por_ha": round(receita_bruta / area, 2),
    }


@router.get("/harvests/{harvest_id}/report.pdf")
async def harvest_report_pdf(harvest_id: int, user: dict = Depends(get_current_user)):
    dre = await harvest_dre(harvest_id, user)

    try:
        import fitz
    except Exception as exc:
        raise HTTPException(500, f"Gerador PDF indisponível: {exc}")

    h = dre["harvest"]
    title = f"Relatório de Safra - {h['crop_name']} {h['year']}" + (f"/{h['year_end']}" if h.get("year_end") else "")
    lines = [
        title, "",
        f"Talhão: {h.get('field_name') or 's/talhão'}",
        f"Área: {h['area_ha']} ha",
        f"Status: {h.get('status') or '-'}",
        "",
        "Resumo financeiro",
        f"Receita bruta: R$ {dre['receita_bruta']:,.2f}",
        f"Custos de produção: R$ {dre['total_custos']:,.2f}",
        f"Encargos financeiros pagos: R$ {dre['encargos_financeiros']:,.2f}",
        f"Resultado líquido: R$ {dre['resultado_liquido']:,.2f}",
        "",
        "Indicadores",
        f"Sacas produzidas: {dre['sacas_produzidas']} sc",
        f"Sacas vendidas: {dre['sacas_vendidas']} sc",
        f"Custo por saca: {'R$ ' + format(dre['custo_por_saca'], ',.2f') if dre['custo_por_saca'] else '-'}",
        f"Receita por ha: R$ {dre['receita_por_ha']:,.2f}",
        f"Margem: {str(dre['margem_pct']) + '%' if dre['margem_pct'] is not None else '-'}",
        "",
        "Custos por categoria",
    ]
    for category, value in dre["custos_por_categoria"].items():
        lines.append(f"- {category}: R$ {value:,.2f}")

    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    y = 50
    for i, line in enumerate(lines):
        fontsize = 16 if i == 0 else 10
        if y > 790:
            page = doc.new_page(width=595, height=842)
            y = 50
        page.insert_text((50, y), line, fontsize=fontsize, fontname="helv")
        y += 24 if i == 0 else 16

    pdf_bytes = doc.tobytes()
    doc.close()
    filename = f"relatorio_safra_{harvest_id}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/calculator")
async def breakeven_calculator(crop_id: str, area_ha: float, total_cost: float):
    with db() as conn:
        price_row = conn.execute(
            "SELECT price_per_sack FROM grain_prices WHERE crop_id=? ORDER BY reference_date DESC LIMIT 1",
            (crop_id,),
        ).fetchone()

    current_price = price_row[0] if price_row else None
    if not current_price:
        raise HTTPException(422, "Sem preço cadastrado para esta cultura. Atualize os preços primeiro.")

    breakeven_total = total_cost / current_price
    breakeven_ha = breakeven_total / area_ha

    return {
        "crop_id": crop_id,
        "area_ha": area_ha,
        "custo_total": total_cost,
        "preco_atual_saca": current_price,
        "ponto_equilibrio_sacas_total": round(breakeven_total, 1),
        "ponto_equilibrio_sacas_ha": round(breakeven_ha, 1),
        "custo_por_ha": round(total_cost / area_ha, 2),
    }
