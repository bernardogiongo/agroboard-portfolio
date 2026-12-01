"""Propriedades — multi-propriedade."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from auth import get_current_user
from database import db

router = APIRouter(prefix="/api/properties", tags=["properties"])


class PropertyIn(BaseModel):
    name: str
    total_ha: float | None = None
    state: str | None = None
    city: str | None = None
    notes: str | None = None


@router.get("/")
async def list_properties(user: dict = Depends(get_current_user)):
    with db() as conn:
        rows = conn.execute(
            """SELECT id, name, total_ha, state, city, notes, created_at
               FROM properties WHERE owner_id=? AND active=1
               ORDER BY created_at""",
            (user["tenant_id"],),
        ).fetchall()
    return [dict(r) for r in rows]


@router.post("/")
async def create_property(body: PropertyIn, user: dict = Depends(get_current_user)):
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "Nome é obrigatório.")
    with db() as conn:
        cur = conn.execute(
            """INSERT INTO properties (owner_id, name, total_ha, state, city, notes)
               VALUES (?,?,?,?,?,?)""",
            (user["tenant_id"], name, body.total_ha, body.state, body.city, body.notes),
        )
    return {"id": cur.lastrowid}


@router.put("/{property_id}")
async def update_property(
    property_id: int, body: PropertyIn, user: dict = Depends(get_current_user)
):
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "Nome é obrigatório.")
    with db() as conn:
        row = conn.execute(
            "SELECT id FROM properties WHERE id=? AND owner_id=? AND active=1",
            (property_id, user["tenant_id"]),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Propriedade não encontrada.")
        conn.execute(
            """UPDATE properties SET name=?, total_ha=?, state=?, city=?, notes=?
               WHERE id=?""",
            (name, body.total_ha, body.state, body.city, body.notes, property_id),
        )
    return {"ok": True}


@router.delete("/{property_id}")
async def delete_property(property_id: int, user: dict = Depends(get_current_user)):
    with db() as conn:
        row = conn.execute(
            "SELECT id FROM properties WHERE id=? AND owner_id=? AND active=1",
            (property_id, user["tenant_id"]),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Propriedade não encontrada.")
        # Soft delete: harvests/warehouse_entries podem referenciar property_id.
        conn.execute("UPDATE properties SET active=0 WHERE id=?", (property_id,))
    return {"ok": True}
