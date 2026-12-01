"""AgroBoard — entry point FastAPI (versão vitrine).

Integrações de pagamento, WhatsApp/OCR, e-mail e gestão de equipe foram
omitidas nesta versão pública. Os dados exibidos são fictícios (seed_demo.py).
"""

import os
from contextlib import asynccontextmanager
from urllib.parse import quote

from dotenv import load_dotenv
load_dotenv()

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from loguru import logger
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from database import db, init_db
from auth import (
    COOKIE_NAME,
    SESSION_MAX_AGE_SECONDS,
    check_password,
    create_session_token,
    destroy_session,
    get_current_user,
    hash_password,
    request_is_authenticated,
)
from routers import applications, costs, credit, dashboard, documents, grains, properties, warehouse
from services.security import (
    CSRFMiddleware,
    cookie_kwargs,
    get_csrf_token,
    is_production,
)

scheduler = AsyncIOScheduler()
limiter = Limiter(key_func=get_remote_address, default_limits=[])


def _validate_startup_env() -> list[str]:
    errs: list[str] = []
    sk = os.getenv("SECRET_KEY", "")
    if not sk or len(sk) < 32:
        errs.append("SECRET_KEY ausente ou < 32 chars")
    return errs


@asynccontextmanager
async def lifespan(app: FastAPI):
    errs = _validate_startup_env()
    if errs:
        for e in errs:
            logger.error("Startup config: {}", e)
        if is_production():
            raise RuntimeError("Startup abortado em production. Pendências: " + " | ".join(errs))
    init_db()
    if os.getenv("DEMO_SEED", "1") == "1":
        from seed_demo import seed_if_empty
        seed_if_empty()
    if os.getenv("ENABLE_SCHEDULER", "0") == "1":
        _setup_scheduler()
        scheduler.start()
    logger.info("AgroBoard (vitrine) iniciado na porta {}", os.getenv("APP_PORT", "8080"))
    yield
    if scheduler.running:
        scheduler.shutdown()


def _setup_scheduler():
    from services.conab import fetch_prices, check_price_alerts

    async def price_job():
        prices = await fetch_prices(os.getenv("CONAB_STATE", "MT"))
        await check_price_alerts(prices)

    for hour in (8, 12, 17):
        scheduler.add_job(price_job, "cron", hour=hour, minute=0, id=f"prices_{hour}", replace_existing=True)


app = FastAPI(
    title="AgroBoard",
    description="Painel de gestão agrícola (versão vitrine)",
    version="0.1.0",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)

app.state.limiter = limiter


@app.exception_handler(RateLimitExceeded)
async def _ratelimit_handler(request: Request, exc: RateLimitExceeded):
    return JSONResponse(
        {"detail": "Muitas tentativas. Aguarde 1 minuto e tente novamente."},
        status_code=429,
    )


_ALLOWED_ORIGINS = [o.strip() for o in os.getenv("ALLOWED_ORIGINS", "http://localhost:8080").split(",")]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_ALLOWED_ORIGINS,
    allow_methods=["GET", "POST", "PUT", "DELETE", "PATCH"],
    allow_headers=["*"],
)
app.add_middleware(CSRFMiddleware)

app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")


def _demo_creds() -> dict:
    return {
        "demo_email": os.getenv("DEMO_EMAIL", "demo@agroboard.example"),
        "demo_password": os.getenv("DEMO_PASSWORD", "demo12345"),
    }


def _render(name: str, request: Request, ctx: dict | None = None, status_code: int = 200):
    base = {"csrf_token": get_csrf_token(request)}
    if ctx:
        base.update(ctx)
    return templates.TemplateResponse(request, name, base, status_code=status_code)


_PUBLIC_PATHS = {"/health", "/login", "/logout"}
_PUBLIC_PREFIXES = ("/static",)


@app.middleware("http")
async def require_login(request: Request, call_next):
    path = request.url.path
    if (
        request.method == "OPTIONS"
        or path in _PUBLIC_PATHS
        or any(path.startswith(p) for p in _PUBLIC_PREFIXES)
        or request_is_authenticated(request)
    ):
        return await call_next(request)
    if path.startswith("/api"):
        return JSONResponse({"detail": "Login necessário"}, status_code=401)
    next_url = path + (f"?{request.url.query}" if request.url.query else "")
    return RedirectResponse(f"/login?next={quote(next_url, safe='')}", status_code=303)


app.include_router(dashboard.router)
app.include_router(grains.router)
app.include_router(warehouse.router)
app.include_router(costs.router)
app.include_router(credit.router)
app.include_router(documents.router)
app.include_router(properties.router)
app.include_router(applications.router)


def _set_session_cookie(response, token: str):
    response.set_cookie(COOKIE_NAME, token, **cookie_kwargs(max_age=SESSION_MAX_AGE_SECONDS))


def _safe_next(url: str) -> str:
    """Só aceita caminhos internos (evita open redirect)."""
    return url if url.startswith("/") and not url.startswith("//") else "/"


@app.get("/")
async def index(request: Request):
    return _render("index.html", request)


@app.get("/login")
async def login_form(request: Request, next: str = "/"):
    if request_is_authenticated(request):
        return RedirectResponse(_safe_next(next), status_code=303)
    return _render("login.html", request, {"next_url": _safe_next(next), "error": None, **_demo_creds()})


@app.post("/login")
@limiter.limit("5/minute")
async def login(request: Request):
    form = await request.form()
    email = str(form.get("email", "")).strip().lower()
    password = str(form.get("password", ""))
    next_url = _safe_next(str(form.get("next", "/") or "/"))

    with db() as conn:
        user = conn.execute(
            "SELECT id, password_hash, active FROM users WHERE email=?", (email,)
        ).fetchone()

    if not user or not user["active"] or not check_password(password, user["password_hash"]):
        return _render(
            "login.html", request,
            {"next_url": next_url, "error": "Email ou senha inválidos.", **_demo_creds()},
            status_code=401,
        )

    ua = request.headers.get("user-agent", "")
    ip = request.client.host if request.client else ""
    token = create_session_token(user["id"], ua, ip)
    response = RedirectResponse(next_url, status_code=303)
    _set_session_cookie(response, token)
    return response


@app.get("/logout")
async def logout(request: Request):
    destroy_session(request.cookies.get(COOKIE_NAME, ""))
    response = RedirectResponse("/login", status_code=303)
    response.delete_cookie(COOKIE_NAME, path="/")
    return response


@app.get("/profile")
async def profile_page(request: Request, user: dict = Depends(get_current_user)):
    with db() as conn:
        props = conn.execute(
            "SELECT id, name, total_ha, state, city FROM properties WHERE owner_id=? AND active=1 ORDER BY created_at",
            (user["tenant_id"],),
        ).fetchall()
    return _render("profile.html", request, {"user": user, "properties": [dict(p) for p in props]})


@app.get("/api/me")
async def get_me(user: dict = Depends(get_current_user)):
    return {"id": user["id"], "name": user["name"], "email": user["email"], "plan": "demo"}


@app.post("/api/profile/password")
async def change_password(request: Request, user: dict = Depends(get_current_user)):
    body = await request.json()
    current = str(body.get("current_password", ""))
    new_pw = str(body.get("new_password", ""))
    confirm = str(body.get("confirm_password", ""))
    if not current or not new_pw:
        return JSONResponse({"ok": False, "detail": "Preencha todos os campos."}, status_code=400)
    if len(new_pw) < 8:
        return JSONResponse({"ok": False, "detail": "Nova senha deve ter ao menos 8 caracteres."}, status_code=400)
    if new_pw != confirm:
        return JSONResponse({"ok": False, "detail": "Senhas não conferem."}, status_code=400)
    with db() as conn:
        row = conn.execute("SELECT password_hash FROM users WHERE id=?", (user["id"],)).fetchone()
    if not row or not check_password(current, row["password_hash"]):
        return JSONResponse({"ok": False, "detail": "Senha atual incorreta."}, status_code=400)
    with db() as conn:
        conn.execute("UPDATE users SET password_hash=? WHERE id=?", (hash_password(new_pw), user["id"]))
    return {"ok": True}


@app.patch("/api/profile")
async def update_profile(request: Request, user: dict = Depends(get_current_user)):
    body = await request.json()
    name = str(body.get("name", "")).strip()[:120]
    if name:
        with db() as conn:
            conn.execute("UPDATE users SET name=? WHERE id=?", (name, user["id"]))
    return {"ok": True}


@app.api_route("/health", methods=["GET", "HEAD"])
async def health():
    return {"status": "ok", "app": "AgroBoard"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "main:app",
        host=os.getenv("APP_HOST", "127.0.0.1"),
        port=int(os.getenv("APP_PORT", "8080")),
        reload=False,
    )
