"""Crédito rural: linhas disponíveis e financiamentos ativos."""

import math
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from auth import get_current_user
from database import db

router = APIRouter(prefix="/api/credit", tags=["credit"])


class CreditCreate(BaseModel):
    credit_line_id: Optional[int] = None
    harvest_id: Optional[int] = None
    annual_cost_harvest_id: Optional[int] = None
    description: str
    institution: Optional[str] = None
    value: float
    annual_rate_pct: float
    payment_frequency: Literal["monthly", "annual"] = "monthly"
    start_date: str
    end_date: str
    total_installments: Optional[int] = None
    installment_value: Optional[float] = None
    paid_installments: Optional[int] = 0
    next_payment_date: Optional[str] = None
    next_payment_value: Optional[float] = None
    notes: Optional[str] = None


class InstallmentPay(BaseModel):
    paid_date: str
    paid_value: Optional[float] = None


class InstallmentHarvestUpdate(BaseModel):
    harvest_id: Optional[int] = None


class CreditUpdate(BaseModel):
    harvest_id: Optional[int] = None
    annual_cost_harvest_id: Optional[int] = None
    description: Optional[str] = None
    institution: Optional[str] = None
    value: Optional[float] = None
    annual_rate_pct: Optional[float] = None
    payment_frequency: Optional[Literal["monthly", "annual"]] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    total_installments: Optional[int] = None
    installment_value: Optional[float] = None
    next_payment_date: Optional[str] = None
    next_payment_value: Optional[float] = None
    status: Optional[str] = None
    notes: Optional[str] = None


@router.get("/lines")
async def list_credit_lines(program: Optional[str] = None, type: Optional[str] = None):
    """Linhas de crédito são globais (dados de referência)."""
    with db() as conn:
        query = "SELECT * FROM credit_lines WHERE active=1"
        params = []
        if program:
            query += " AND program LIKE ?"
            params.append(f"%{program}%")
        if type:
            query += " AND type=?"
            params.append(type)
        query += " ORDER BY annual_rate_pct ASC"
        rows = conn.execute(query, params).fetchall()
    return [dict(r) for r in rows]


@router.get("/lines/{line_id}")
async def get_credit_line(line_id: int):
    with db() as conn:
        row = conn.execute("SELECT * FROM credit_lines WHERE id=?", (line_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Linha não encontrada")
    return dict(row)


@router.get("/simulate")
async def simulate_credit(
    value: float,
    annual_rate_pct: float,
    term_months: int,
    grace_period_months: int = 0,
    payment_frequency: Literal["monthly", "annual"] = "monthly",
):
    if term_months <= 0 or value <= 0:
        raise HTTPException(400, "Valores inválidos")
    if grace_period_months < 0 or grace_period_months >= term_months:
        raise HTTPException(400, "Carência deve ser menor que o prazo")

    amortizing_months = term_months - grace_period_months
    period_months = 12 if payment_frequency == "annual" else 1
    periods = max(1, math.ceil(amortizing_months / period_months))
    period_rate = annual_rate_pct / 100 if payment_frequency == "annual" else annual_rate_pct / 100 / 12

    if period_rate == 0:
        installment = value / periods
    else:
        installment = value * (period_rate * (1 + period_rate) ** periods) / \
                      ((1 + period_rate) ** periods - 1)

    total_paid = installment * periods
    total_interest = total_paid - value

    return {
        "valor_financiado": value,
        "taxa_anual_pct": annual_rate_pct,
        "payment_frequency": payment_frequency,
        "periodos": periods,
        "taxa_periodo_pct": round(period_rate * 100, 4),
        "taxa_mensal_pct": round((annual_rate_pct / 100 / 12) * 100, 4),
        "prazo_meses": term_months,
        "carencia_meses": grace_period_months,
        "parcela_periodica": round(installment, 2),
        "parcela_mensal": round(installment, 2) if payment_frequency == "monthly" else None,
        "parcela_anual": round(installment, 2) if payment_frequency == "annual" else None,
        "total_pago": round(total_paid, 2),
        "total_juros": round(total_interest, 2),
    }


@router.get("/active")
async def list_active_credits(user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    with db() as conn:
        rows = conn.execute(
            """SELECT c.*, cl.name as linha_nome, cl.program
               FROM credits c
               LEFT JOIN credit_lines cl ON cl.id = c.credit_line_id
               WHERE c.status = 'ativo' AND c.tenant_id=?
               ORDER BY c.next_payment_date ASC""",
            (tid,),
        ).fetchall()
    return [dict(r) for r in rows]


@router.get("/active/upcoming")
async def upcoming_payments(days: int = 30, user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    with db() as conn:
        rows = conn.execute(
            """SELECT ci.*, c.description as financiamento, c.institution
               FROM credit_installments ci
               JOIN credits c ON c.id = ci.credit_id
               WHERE ci.paid = 0 AND c.tenant_id=?
                 AND ci.due_date <= date('now','localtime',? || ' days')
               ORDER BY ci.due_date ASC""",
            (tid, f"+{days}"),
        ).fetchall()
    return [dict(r) for r in rows]


@router.get("/debt-position")
async def debt_position(harvest_id: Optional[int] = None, user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    with db() as conn:
        credit_rows = conn.execute(
            """SELECT c.id, c.description, c.institution, c.value, c.annual_rate_pct,
                      c.payment_frequency,
                      c.status, c.next_payment_date, c.next_payment_value,
                      COALESCE(SUM(CASE WHEN ci.paid=0 THEN ci.value ELSE 0 END), 0) AS saldo_devedor,
                      COUNT(CASE WHEN ci.paid=0 THEN 1 END) AS parcelas_abertas
               FROM credits c
               LEFT JOIN credit_installments ci ON ci.credit_id=c.id
               WHERE c.status='ativo' AND c.tenant_id=?
               GROUP BY c.id
               ORDER BY c.next_payment_date ASC""",
            (tid,),
        ).fetchall()

        if harvest_id:
            cost_rows = conn.execute(
                """SELECT h.id, h.year, h.year_end, cr.name as crop_name, h.area_ha,
                          COALESCE(SUM(pc.total_value), 0) as total_custos, h.status
                   FROM harvests h
                   JOIN crops cr ON cr.id=h.crop_id
                   LEFT JOIN production_costs pc ON pc.harvest_id=h.id AND pc.tenant_id=?
                   WHERE h.id=? AND h.tenant_id=?
                   GROUP BY h.id""",
                (tid, harvest_id, tid),
            ).fetchall()
        else:
            cost_rows = conn.execute(
                """SELECT h.id, h.year, h.year_end, cr.name as crop_name, h.area_ha,
                          COALESCE(SUM(pc.total_value), 0) as total_custos, h.status
                   FROM harvests h
                   JOIN crops cr ON cr.id=h.crop_id
                   LEFT JOIN production_costs pc ON pc.harvest_id=h.id AND pc.tenant_id=?
                   WHERE h.status='em_andamento' AND h.tenant_id=?
                   GROUP BY h.id""",
                (tid, tid),
            ).fetchall()

    total_credito = sum(r["saldo_devedor"] for r in credit_rows)
    total_custos = sum(r["total_custos"] for r in cost_rows)

    return {
        "creditos_ativos": [dict(r) for r in credit_rows],
        "total_credito_em_aberto": round(total_credito, 2),
        "custos_safras": [dict(r) for r in cost_rows],
        "total_custos_producao": round(total_custos, 2),
        "total_divida_atual": round(total_credito + total_custos, 2),
    }


@router.post("/active")
async def create_credit(body: CreditCreate, user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    with db() as conn:
        total_installments = body.total_installments if body.total_installments and body.total_installments > 0 else None
        paid_installments = body.paid_installments if body.paid_installments and body.paid_installments > 0 else 0
        first_payment_date = body.next_payment_date or body.start_date
        first_payment_value = body.next_payment_value or body.installment_value
        interval_months = 12 if body.payment_frequency == "annual" else 1

        if total_installments and not first_payment_value:
            first_payment_value = round(body.value / total_installments, 2)

        if not total_installments and paid_installments and first_payment_date and first_payment_value:
            total_installments = paid_installments + 1

        if total_installments:
            paid_installments = min(paid_installments, total_installments)

        if paid_installments and body.next_payment_date:
            first_payment_date = _add_months(
                _parse_date(body.next_payment_date),
                -interval_months * paid_installments,
            ).isoformat()

        cur = conn.execute(
            """INSERT INTO credits
               (tenant_id, credit_line_id, harvest_id, annual_cost_harvest_id, description,
                institution, value, annual_rate_pct, payment_frequency, start_date, end_date,
                total_installments, installment_value, next_payment_date, next_payment_value, notes)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (tid, body.credit_line_id, body.harvest_id, body.annual_cost_harvest_id,
             body.description, body.institution, body.value,
             body.annual_rate_pct, body.payment_frequency, body.start_date, body.end_date,
             total_installments, first_payment_value,
             first_payment_date if first_payment_value else body.next_payment_date,
             first_payment_value, body.notes),
        )
        credit_id = cur.lastrowid

        installment_count = total_installments or (1 if first_payment_date and first_payment_value else 0)
        if installment_count:
            first = _parse_date(first_payment_date)
            inst_value = first_payment_value or round(body.value / installment_count, 2)

            for i in range(installment_count):
                due = _add_months(first, interval_months * i)
                conn.execute(
                    """INSERT INTO credit_installments
                       (credit_id, installment_number, due_date, value, paid, paid_date, paid_value)
                       VALUES (?,?,?,?,?,?,?)""",
                    (
                        credit_id, i + 1, due.isoformat(), inst_value,
                        1 if i < paid_installments else 0,
                        due.isoformat() if i < paid_installments else None,
                        inst_value if i < paid_installments else None,
                    ),
                )

        annual_projection = _sync_next_annual_installment_cost(conn, credit_id, tid)
        _refresh_credit_next_payment(conn, credit_id)

    return {
        "id": credit_id,
        "annual_cost_projection": annual_projection,
        "paid_installments": paid_installments,
    }


@router.patch("/active/{credit_id}")
async def update_credit(credit_id: int, body: CreditUpdate, user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    fields, vals = [], []
    for col in [
        "harvest_id", "annual_cost_harvest_id", "description", "institution", "value",
        "annual_rate_pct", "payment_frequency", "start_date", "end_date",
        "total_installments", "installment_value", "next_payment_date",
        "next_payment_value", "status", "notes",
    ]:
        val = getattr(body, col)
        if val is not None:
            fields.append(f"{col}=?")
            vals.append(val)

    with db() as conn:
        row = conn.execute(
            "SELECT id FROM credits WHERE id=? AND tenant_id=?", (credit_id, tid)
        ).fetchone()
        if not row:
            raise HTTPException(404, "Crédito não encontrado")
        if fields:
            conn.execute(
                f"UPDATE credits SET {', '.join(fields)} WHERE id=? AND tenant_id=?",
                (*vals, credit_id, tid),
            )
        if body.annual_cost_harvest_id is not None:
            _move_next_annual_projection(conn, credit_id, body.annual_cost_harvest_id, tid)
        annual_projection = _sync_next_annual_installment_cost(conn, credit_id, tid)
        _refresh_credit_next_payment(conn, credit_id)
    return {"ok": True, "annual_cost_projection": annual_projection}


@router.delete("/active/{credit_id}")
async def delete_credit(credit_id: int, user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    with db() as conn:
        row = conn.execute(
            "SELECT id FROM credits WHERE id=? AND tenant_id=?", (credit_id, tid)
        ).fetchone()
        if not row:
            raise HTTPException(404, "Crédito não encontrado")
        cost_ids = [
            r[0] for r in conn.execute(
                "SELECT production_cost_id FROM credit_installments WHERE credit_id=? AND production_cost_id IS NOT NULL",
                (credit_id,),
            ).fetchall()
        ]
        conn.execute("DELETE FROM credit_installments WHERE credit_id=?", (credit_id,))
        conn.execute("DELETE FROM credits WHERE id=? AND tenant_id=?", (credit_id, tid))
        for cost_id in cost_ids:
            conn.execute("DELETE FROM production_costs WHERE id=? AND tenant_id=?", (cost_id, tid))
    return {"ok": True, "deleted_id": credit_id}


@router.get("/active/{credit_id}/installments")
async def list_installments(credit_id: int, user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    with db() as conn:
        credit = conn.execute(
            "SELECT id FROM credits WHERE id=? AND tenant_id=?", (credit_id, tid)
        ).fetchone()
        if not credit:
            raise HTTPException(404, "Crédito não encontrado")
        rows = conn.execute(
            """SELECT ci.*, h.crop_id AS harvest_crop_id, h.field_name AS harvest_field_name,
                      h.year AS harvest_year, h.year_end AS harvest_year_end,
                      cr.name AS harvest_crop_name
               FROM credit_installments ci
               LEFT JOIN harvests h ON h.id=ci.harvest_id
               LEFT JOIN crops cr ON cr.id=h.crop_id
               WHERE ci.credit_id=? ORDER BY ci.due_date""",
            (credit_id,),
        ).fetchall()
    return [dict(r) for r in rows]


@router.patch("/active/{credit_id}/installments/{inst_id}/harvest")
async def set_installment_harvest(
    credit_id: int, inst_id: int, body: InstallmentHarvestUpdate,
    user: dict = Depends(get_current_user),
):
    tid = user["tenant_id"]
    with db() as conn:
        _verify_credit_tenant(conn, credit_id, tid)
        result = _sync_installment_cost(conn, credit_id, inst_id, body.harvest_id, tid)
        _refresh_credit_next_payment(conn, credit_id)
    return result


@router.patch("/active/{credit_id}/installments/{inst_id}/pay")
async def pay_installment(
    credit_id: int, inst_id: int, body: InstallmentPay,
    user: dict = Depends(get_current_user),
):
    tid = user["tenant_id"]
    with db() as conn:
        _verify_credit_tenant(conn, credit_id, tid)
        inst = conn.execute(
            "SELECT * FROM credit_installments WHERE id=? AND credit_id=?",
            (inst_id, credit_id),
        ).fetchone()
        if not inst:
            raise HTTPException(404, "Parcela não encontrada")
        conn.execute(
            "UPDATE credit_installments SET paid=1, paid_date=?, paid_value=? WHERE id=?",
            (body.paid_date, body.paid_value or inst["value"], inst_id),
        )
        _refresh_credit_next_payment(conn, credit_id)
        annual_projection = _sync_next_annual_installment_cost(conn, credit_id, tid)
    return {"ok": True, "annual_cost_projection": annual_projection}


@router.patch("/active/{credit_id}/installments/{inst_id}/unpay")
async def unpay_installment(
    credit_id: int, inst_id: int, user: dict = Depends(get_current_user)
):
    tid = user["tenant_id"]
    with db() as conn:
        _verify_credit_tenant(conn, credit_id, tid)
        inst = conn.execute(
            "SELECT * FROM credit_installments WHERE id=? AND credit_id=?",
            (inst_id, credit_id),
        ).fetchone()
        if not inst:
            raise HTTPException(404, "Parcela não encontrada")
        conn.execute(
            "UPDATE credit_installments SET paid=0, paid_date=NULL, paid_value=NULL WHERE id=?",
            (inst_id,),
        )
        conn.execute("UPDATE credits SET status='ativo' WHERE id=?", (credit_id,))
        _refresh_credit_next_payment(conn, credit_id)
        annual_projection = _sync_next_annual_installment_cost(conn, credit_id, tid)
    return {"ok": True, "annual_cost_projection": annual_projection}


# ── helpers ──────────────────────────────────────────────────────────────────

def _verify_credit_tenant(conn, credit_id: int, tenant_id: int):
    row = conn.execute(
        "SELECT id FROM credits WHERE id=? AND tenant_id=?", (credit_id, tenant_id)
    ).fetchone()
    if not row:
        raise HTTPException(404, "Crédito não encontrado")


def _parse_date(value: str):
    from datetime import date as _date
    try:
        return _date.fromisoformat(value)
    except Exception:
        return _date.today()


def _add_months(start, months: int):
    import calendar
    from datetime import date as _date
    month = start.month + months
    year = start.year + (month - 1) // 12
    month = ((month - 1) % 12) + 1
    day = min(start.day, calendar.monthrange(year, month)[1])
    return _date(year, month, day)


def _refresh_credit_next_payment(conn, credit_id: int) -> None:
    next_inst = conn.execute(
        """SELECT due_date, value FROM credit_installments
           WHERE credit_id=? AND paid=0 ORDER BY due_date, installment_number, id LIMIT 1""",
        (credit_id,),
    ).fetchone()
    if next_inst:
        conn.execute(
            "UPDATE credits SET next_payment_date=?, next_payment_value=?, status='ativo' WHERE id=?",
            (next_inst["due_date"], next_inst["value"], credit_id),
        )
    else:
        conn.execute(
            "UPDATE credits SET next_payment_date=NULL, next_payment_value=NULL, status='quitado' WHERE id=?",
            (credit_id,),
        )


def _move_next_annual_projection(conn, credit_id: int, harvest_id: int, tenant_id: int) -> None:
    inst = conn.execute(
        """SELECT id, production_cost_id FROM credit_installments
           WHERE credit_id=? AND paid=0 AND production_cost_id IS NOT NULL
           ORDER BY due_date, installment_number, id LIMIT 1""",
        (credit_id,),
    ).fetchone()
    if inst:
        _sync_installment_cost(conn, credit_id, inst["id"], harvest_id, tenant_id)


def _sync_next_annual_installment_cost(conn, credit_id: int, tenant_id: int) -> dict:
    credit = conn.execute("SELECT * FROM credits WHERE id=?", (credit_id,)).fetchone()
    if not credit or credit["payment_frequency"] != "annual":
        return {"created": False, "reason": "not_annual"}

    inst = conn.execute(
        """SELECT * FROM credit_installments
           WHERE credit_id=? AND paid=0
           ORDER BY due_date ASC, installment_number ASC, id ASC
           LIMIT 1""",
        (credit_id,),
    ).fetchone()
    if not inst:
        return {"created": False, "reason": "no_open_installment"}
    if inst["production_cost_id"]:
        return {
            "created": False,
            "reason": "already_projected",
            "production_cost_id": inst["production_cost_id"],
            "harvest_id": inst["harvest_id"],
        }

    target_harvest = _find_next_harvest(conn, credit, _parse_date(inst["due_date"]), tenant_id)
    if not target_harvest:
        return {"created": False, "reason": "no_next_harvest"}

    return _sync_installment_cost(conn, credit_id, inst["id"], target_harvest["id"], tenant_id)


def _sync_installment_cost(conn, credit_id: int, inst_id: int, harvest_id: Optional[int], tenant_id: int) -> dict:
    credit = conn.execute("SELECT * FROM credits WHERE id=?", (credit_id,)).fetchone()
    if not credit:
        raise HTTPException(404, "Crédito não encontrado")

    inst = conn.execute(
        "SELECT * FROM credit_installments WHERE id=? AND credit_id=?",
        (inst_id, credit_id),
    ).fetchone()
    if not inst:
        raise HTTPException(404, "Parcela não encontrada")

    if not harvest_id:
        cost_id = inst["production_cost_id"]
        conn.execute(
            "UPDATE credit_installments SET harvest_id=NULL, production_cost_id=NULL WHERE id=?",
            (inst_id,),
        )
        if cost_id:
            conn.execute("DELETE FROM production_costs WHERE id=? AND tenant_id=?", (cost_id, tenant_id))
        return {"ok": True, "created": False, "cleared": True}

    installment_number = inst["installment_number"] or inst["id"]
    harvest = conn.execute(
        "SELECT id FROM harvests WHERE id=? AND tenant_id=?", (harvest_id, tenant_id)
    ).fetchone()
    if not harvest:
        raise HTTPException(404, "Safra não encontrada")

    description = f"Parcela de crédito: {credit['description']} (parcela {installment_number})"
    notes = f"Gerado automaticamente a partir do crédito #{credit_id}."

    if inst["production_cost_id"]:
        cost_id = inst["production_cost_id"]
        conn.execute(
            """UPDATE production_costs
               SET harvest_id=?, category='financeiro', description=?, supplier=?,
                   total_value=?, cost_date=?, notes=?
               WHERE id=? AND tenant_id=?""",
            (harvest_id, description, credit["institution"], inst["value"],
             inst["due_date"], notes, cost_id, tenant_id),
        )
        created = False
    else:
        cur = conn.execute(
            """INSERT INTO production_costs
               (tenant_id, harvest_id, category, description, supplier, total_value, cost_date, notes)
               VALUES (?,?,?,?,?,?,?,?)""",
            (tenant_id, harvest_id, "financeiro", description,
             credit["institution"], inst["value"], inst["due_date"], notes),
        )
        cost_id = cur.lastrowid
        created = True

    conn.execute(
        "UPDATE credit_installments SET harvest_id=?, production_cost_id=? WHERE id=?",
        (harvest_id, cost_id, inst_id),
    )
    return {"ok": True, "created": created, "production_cost_id": cost_id, "harvest_id": harvest_id}


def _find_next_harvest(conn, credit, due_date, tenant_id: int):
    if credit["annual_cost_harvest_id"]:
        return conn.execute(
            "SELECT * FROM harvests WHERE id=? AND tenant_id=?",
            (credit["annual_cost_harvest_id"], tenant_id),
        ).fetchone()

    if not credit["harvest_id"]:
        return conn.execute(
            """SELECT * FROM harvests
               WHERE tenant_id=? AND year <= ? AND COALESCE(year_end, year) >= ?
               ORDER BY year ASC, COALESCE(year_end, year) ASC, id ASC
               LIMIT 1""",
            (tenant_id, due_date.year, due_date.year),
        ).fetchone()

    current = conn.execute(
        "SELECT * FROM harvests WHERE id=? AND tenant_id=?", (credit["harvest_id"], tenant_id)
    ).fetchone()
    if not current:
        return None

    rows = conn.execute(
        """SELECT * FROM harvests
           WHERE tenant_id=? AND id<>?
             AND (
               year > ?
               OR (year = ? AND id > ?)
               OR COALESCE(year_end, year) > COALESCE(?, ?)
             )
           ORDER BY year ASC, COALESCE(year_end, year) ASC, id ASC""",
        (tenant_id, current["id"], current["year"], current["year"],
         current["id"], current["year_end"], current["year"]),
    ).fetchall()
    if not rows:
        return None

    candidates = [
        r for r in rows
        if r["year"] <= due_date.year <= (r["year_end"] or r["year"])
    ]
    if not candidates:
        return None

    if current["field_name"]:
        same_field = [r for r in candidates if r["field_name"] == current["field_name"]]
        if same_field:
            candidates = same_field

    same_crop = [r for r in candidates if r["crop_id"] == current["crop_id"]]
    if same_crop:
        candidates = same_crop

    return candidates[0]
