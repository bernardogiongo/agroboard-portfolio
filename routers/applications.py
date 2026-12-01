"""Registro de aplicações (defensivos, fertilizantes, semeadura) por talhão/safra."""

from datetime import date, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from auth import get_current_user
from database import db

router = APIRouter(prefix="/api/applications", tags=["applications"])

KINDS = {
    "herbicida": "Herbicida",
    "fungicida": "Fungicida",
    "inseticida": "Inseticida",
    "dessecacao": "Dessecação",
    "fertilizante": "Fertilizante",
    "adubacao_cobertura": "Adubação de cobertura",
    "calagem": "Calagem",
    "semeadura": "Semeadura",
    "tratamento_semente": "Tratamento de semente",
    "outro": "Outro",
}
UNITS = {"L", "mL", "kg", "g", "t", "sc"}
# Produtos com carência (intervalo até a colheita) — só para defensivos.
WITHDRAWAL_KINDS = {"herbicida", "fungicida", "inseticida", "dessecacao"}


class ApplicationCreate(BaseModel):
    harvest_id: int
    app_date: str
    kind: str
    product: str = Field(min_length=2, max_length=120)
    dose_per_ha: float = Field(gt=0)
    unit: str
    area_ha: Optional[float] = Field(default=None, gt=0)   # padrão: área toda da safra
    operator: Optional[str] = Field(default=None, max_length=80)
    withdrawal_days: Optional[int] = Field(default=None, ge=0, le=365)
    notes: Optional[str] = Field(default=None, max_length=500)


def _parse_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise HTTPException(400, "Data inválida. Use AAAA-MM-DD.")


def _row(r) -> dict:
    d = dict(r)
    d["kind_label"] = KINDS.get(d["kind"], d["kind"])
    wd = d.get("withdrawal_days")
    d["safe_harvest_date"] = (
        (date.fromisoformat(d["app_date"]) + timedelta(days=wd)).isoformat()
        if wd is not None and d["kind"] in WITHDRAWAL_KINDS else None
    )
    return d


@router.get("/kinds")
async def list_kinds(user: dict = Depends(get_current_user)):
    return [{"id": k, "label": v, "withdrawal": k in WITHDRAWAL_KINDS} for k, v in KINDS.items()]


@router.get("")
async def list_applications(
    harvest_id: Optional[int] = None, user: dict = Depends(get_current_user)
):
    tid = user["tenant_id"]
    sql = (
        "SELECT a.*, c.name AS crop_name, h.field_name, h.year, h.year_end "
        "FROM applications a JOIN harvests h ON h.id=a.harvest_id "
        "JOIN crops c ON c.id=h.crop_id WHERE a.tenant_id=?"
    )
    args: list = [tid]
    if harvest_id:
        sql += " AND a.harvest_id=?"
        args.append(harvest_id)
    sql += " ORDER BY a.app_date DESC, a.id DESC LIMIT 300"
    with db() as conn:
        rows = conn.execute(sql, args).fetchall()
    return [_row(r) for r in rows]


@router.post("")
async def create_application(body: ApplicationCreate, user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    if body.kind not in KINDS:
        raise HTTPException(400, "Tipo de aplicação inválido.")
    if body.unit not in UNITS:
        raise HTTPException(400, "Unidade inválida.")
    _parse_date(body.app_date)
    if body.withdrawal_days is not None and body.kind not in WITHDRAWAL_KINDS:
        raise HTTPException(400, "Carência só se aplica a defensivos.")

    with db() as conn:
        harvest = conn.execute(
            "SELECT id, area_ha FROM harvests WHERE id=? AND tenant_id=?", (body.harvest_id, tid)
        ).fetchone()
        if not harvest:
            raise HTTPException(404, "Safra não encontrada.")
        area = body.area_ha if body.area_ha is not None else float(harvest["area_ha"])
        if area > float(harvest["area_ha"]) * 1.0001:
            raise HTTPException(400, "A área aplicada não pode passar da área da safra.")
        cur = conn.execute(
            """INSERT INTO applications
               (tenant_id, harvest_id, app_date, kind, product, dose_per_ha, unit,
                area_ha, total_qty, operator, withdrawal_days, notes)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (tid, body.harvest_id, body.app_date, body.kind, body.product.strip(),
             body.dose_per_ha, body.unit, area, round(body.dose_per_ha * area, 3),
             (body.operator or "").strip() or None, body.withdrawal_days,
             (body.notes or "").strip() or None),
        )
    return {"id": cur.lastrowid}


@router.delete("/{app_id}")
async def delete_application(app_id: int, user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    with db() as conn:
        row = conn.execute(
            "SELECT id FROM applications WHERE id=? AND tenant_id=?", (app_id, tid)
        ).fetchone()
        if not row:
            raise HTTPException(404, "Aplicação não encontrada.")
        conn.execute("DELETE FROM applications WHERE id=? AND tenant_id=?", (app_id, tid))
    return {"ok": True, "deleted_id": app_id}


@router.get("/summary")
async def applications_summary(harvest_id: int, user: dict = Depends(get_current_user)):
    """Totais por produto e a primeira data segura de colheita (maior carência)."""
    tid = user["tenant_id"]
    with db() as conn:
        if not conn.execute(
            "SELECT 1 FROM harvests WHERE id=? AND tenant_id=?", (harvest_id, tid)
        ).fetchone():
            raise HTTPException(404, "Safra não encontrada.")
        rows = conn.execute(
            "SELECT * FROM applications WHERE harvest_id=? AND tenant_id=? ORDER BY app_date",
            (harvest_id, tid),
        ).fetchall()
    items = [_row(r) for r in rows]
    by_product: dict[tuple, dict] = {}
    for a in items:
        key = (a["product"].lower(), a["unit"])
        agg = by_product.setdefault(
            key, {"product": a["product"], "unit": a["unit"], "kind": a["kind_label"],
                  "applications": 0, "total_qty": 0.0}
        )
        agg["applications"] += 1
        agg["total_qty"] = round(agg["total_qty"] + (a["total_qty"] or 0), 3)
    safe_dates = [a["safe_harvest_date"] for a in items if a["safe_harvest_date"]]
    return {
        "count": len(items),
        "last_application": items[-1]["app_date"] if items else None,
        "products": sorted(by_product.values(), key=lambda p: -p["applications"]),
        "safe_harvest_date": max(safe_dates) if safe_dates else None,
    }
