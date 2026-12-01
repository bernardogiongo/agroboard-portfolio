"""Documentos recebidos via WhatsApp (NFs, comprovantes)."""

import json
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from loguru import logger
from pydantic import BaseModel

from auth import get_current_user
from database import db

router = APIRouter(prefix="/api/documents", tags=["documents"])


class LinkToHarvest(BaseModel):
    harvest_id: int
    category: str
    description: Optional[str] = None


@router.get("/")
async def list_documents(
    type: Optional[str] = None,
    status: Optional[str] = None,
    harvest_id: Optional[int] = None,
    limit: int = 50,
    user: dict = Depends(get_current_user),
):
    tid = user["tenant_id"]
    with db() as conn:
        query = """
            SELECT d.*,
                   (SELECT pc.harvest_id FROM production_costs pc WHERE pc.document_id=d.id LIMIT 1) AS linked_harvest_id
            FROM documents d
            WHERE d.tenant_id=?
        """
        params: list = [tid]
        if type:
            query += " AND d.type=?"
            params.append(type)
        if status == "pending":
            query += " AND d.processed=0"
        elif status == "processed":
            query += " AND d.processed=1"
        if harvest_id:
            query += " AND EXISTS (SELECT 1 FROM production_costs pc WHERE pc.document_id=d.id AND pc.harvest_id=?)"
            params.append(harvest_id)
        query += " ORDER BY d.created_at DESC LIMIT ?"
        params.append(limit)
        rows = conn.execute(query, params).fetchall()

    result = []
    for r in rows:
        d = dict(r)
        if d.get("extracted_data") and isinstance(d["extracted_data"], str):
            try:
                d["extracted_data"] = json.loads(d["extracted_data"])
            except json.JSONDecodeError:
                pass
        result.append(d)
    return result


@router.get("/{doc_id}")
async def get_document(doc_id: int, user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    with db() as conn:
        row = conn.execute(
            "SELECT * FROM documents WHERE id=? AND tenant_id=?", (doc_id, tid)
        ).fetchone()
    if not row:
        raise HTTPException(404, "Documento não encontrado")
    d = dict(row)
    if d.get("extracted_data") and isinstance(d["extracted_data"], str):
        try:
            d["extracted_data"] = json.loads(d["extracted_data"])
        except json.JSONDecodeError:
            pass
    return d


@router.delete("/{doc_id}")
async def delete_document(doc_id: int, user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    with db() as conn:
        doc = conn.execute(
            "SELECT * FROM documents WHERE id=? AND tenant_id=?", (doc_id, tid)
        ).fetchone()
        if not doc:
            raise HTTPException(404, "Documento não encontrado")

        file_path = doc["file_path"]
        if file_path:
            from pathlib import Path
            p = Path(file_path)
            if p.exists():
                p.unlink()
                logger.info("Arquivo removido: {}", file_path)

        conn.execute("UPDATE production_costs SET document_id=NULL WHERE document_id=?", (doc_id,))
        conn.execute("DELETE FROM documents WHERE id=? AND tenant_id=?", (doc_id, tid))

    return {"ok": True, "deleted_id": doc_id}


@router.post("/{doc_id}/link-to-cost")
async def link_document_to_cost(
    doc_id: int, body: LinkToHarvest, user: dict = Depends(get_current_user)
):
    tid = user["tenant_id"]
    with db() as conn:
        doc = conn.execute(
            "SELECT * FROM documents WHERE id=? AND tenant_id=?", (doc_id, tid)
        ).fetchone()
        if not doc:
            raise HTTPException(404, "Documento não encontrado")

        extracted = {}
        if doc["extracted_data"]:
            try:
                extracted = json.loads(doc["extracted_data"])
            except json.JSONDecodeError:
                pass

        total_value = 0.0
        description = body.description or extracted.get("descricao", "Custo via documento")

        if extracted.get("valor_total"):
            total_value = float(extracted["valor_total"])
        elif extracted.get("valor"):
            total_value = float(extracted["valor"])

        if total_value == 0:
            raise HTTPException(422, "Não foi possível extrair valor do documento. Informe manualmente.")

        from datetime import date
        cost_date = extracted.get("data") or date.today().isoformat()
        supplier = extracted.get("fornecedor") or extracted.get("favorecido")

        cur = conn.execute(
            """INSERT INTO production_costs
               (tenant_id, harvest_id, category, description, supplier, total_value, cost_date, document_id)
               VALUES (?,?,?,?,?,?,?,?)""",
            (tid, body.harvest_id, body.category, description,
             supplier, total_value, cost_date, doc_id),
        )
        conn.execute("UPDATE documents SET processed=1 WHERE id=?", (doc_id,))
    return {"cost_id": cur.lastrowid, "total_value": total_value}


@router.get("/{doc_id}/file")
async def serve_document_file(doc_id: int, user: dict = Depends(get_current_user)):
    from pathlib import Path
    from fastapi.responses import FileResponse

    tid = user["tenant_id"]
    with db() as conn:
        row = conn.execute(
            "SELECT file_path, type FROM documents WHERE id=? AND tenant_id=?", (doc_id, tid)
        ).fetchone()
    if not row or not row["file_path"]:
        raise HTTPException(404, "Arquivo não encontrado")
    path = Path(row["file_path"])
    if not path.exists():
        raise HTTPException(404, "Arquivo removido do disco")
    suffix = path.suffix.lower()
    media_type = (
        "application/pdf" if suffix == ".pdf"
        else "image/jpeg" if suffix in (".jpg", ".jpeg")
        else "image/png"
    )
    return FileResponse(path, media_type=media_type, filename=path.name)
