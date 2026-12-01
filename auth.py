"""Autenticação do AgroBoard (versão vitrine).

Mudanças de segurança (Fase 1):
- SECRET_KEY validada na importação (fail-fast em fraca/dev).
- Sessões agora têm SID opaco (`secrets.token_urlsafe`) persistido em `sessions`,
  em vez de `user_id.issued_at.hmac`. Cookies antigos viram inválidos.
"""

import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, Request

from database import db

COOKIE_NAME = "agroboard_session"
SESSION_MAX_AGE_SECONDS = 60 * 60 * 24 * 30
SESSION_IDLE_DAYS = 30

_WEAK_SECRETS = {"agroboard-dev-secret", "troque-esta-chave", "changeme", "secret"}


def _validate_secret_key() -> str:
    secret = os.getenv("SECRET_KEY", "")
    if not secret or secret in _WEAK_SECRETS or len(secret) < 32:
        raise RuntimeError(
            "SECRET_KEY ausente, fraca ou < 32 chars. "
            "Gere com: python -c \"import secrets; print(secrets.token_hex(32))\""
        )
    return secret


_SECRET_KEY = _validate_secret_key()


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    key = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 200000)
    return salt.hex() + ":" + key.hex()


def check_password(password: str, stored: str) -> bool:
    try:
        salt_hex, key_hex = stored.split(":", 1)
        salt = bytes.fromhex(salt_hex)
        key = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 200000)
        return hmac.compare_digest(key.hex(), key_hex)
    except Exception:
        return False


def create_session_token(user_id: int, user_agent: str = "", ip: str = "") -> str:
    sid = secrets.token_urlsafe(32)
    with db() as conn:
        conn.execute(
            """INSERT INTO sessions (id, user_id, user_agent, ip)
               VALUES (?,?,?,?)""",
            (sid, user_id, (user_agent or "")[:255], (ip or "")[:64]),
        )
    return sid


def get_user_id_from_token(token: str) -> int | None:
    if not token or len(token) < 16:
        return None
    with db() as conn:
        row = conn.execute(
            """SELECT user_id, last_seen FROM sessions WHERE id=?""",
            (token,),
        ).fetchone()
        if not row:
            return None
        try:
            last_seen = datetime.strptime(row["last_seen"], "%Y-%m-%d %H:%M:%S")
        except (ValueError, TypeError):
            last_seen = datetime.now()
        if datetime.now() - last_seen > timedelta(days=SESSION_IDLE_DAYS):
            conn.execute("DELETE FROM sessions WHERE id=?", (token,))
            return None
        conn.execute(
            "UPDATE sessions SET last_seen=datetime('now','localtime') WHERE id=?",
            (token,),
        )
        return row["user_id"]


def destroy_session(token: str) -> None:
    if not token:
        return
    with db() as conn:
        conn.execute("DELETE FROM sessions WHERE id=?", (token,))


def request_is_authenticated(request: Request) -> bool:
    token = request.cookies.get(COOKIE_NAME, "")
    return get_user_id_from_token(token) is not None


def get_current_user(request: Request) -> dict:
    """FastAPI dependency — retorna usuário logado ou levanta 401."""
    token = request.cookies.get(COOKIE_NAME, "")
    user_id = get_user_id_from_token(token)
    if not user_id:
        raise HTTPException(status_code=401, detail="Login necessário")
    with db() as conn:
        user = conn.execute(
            "SELECT id, email, name, active FROM users WHERE id=? AND active=1",
            (user_id,),
        ).fetchone()
        if not user:
            raise HTTPException(status_code=401, detail="Usuário não encontrado")
        user = dict(user)
        user["tenant_id"] = user["id"]
    return user
