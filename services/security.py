"""CSRF protection via double-submit cookie, implemented as proper ASGI middleware.

Why ASGI class instead of @app.middleware("http"):
  BaseHTTPMiddleware (used by @app.middleware) creates a fresh Receive channel
  between middleware and endpoint. Body consumed in the middleware (via
  request.form() or request.body()) is lost on the endpoint side, even with
  _replay_recv hacks on request._receive. Native ASGI middleware operates on
  the same scope/receive throughout, so body replay actually reaches the
  downstream handler.
"""

import os
import secrets
from urllib.parse import parse_qs

from starlette.datastructures import Headers, MutableHeaders, State
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send


CSRF_COOKIE = "csrf-token"
CSRF_COOKIE_NAME = CSRF_COOKIE
CSRF_HEADER_NAME = "x-csrf-token"
CSRF_FORM_FIELD = "_csrf"

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

# Webhooks têm verificação própria (signature). Static/health são triviais GET.
CSRF_BYPASS_PATHS: set[str] = set()
CSRF_BYPASS_PREFIXES = ("/static/", "/health")


def is_production() -> bool:
    return os.getenv("ENV", "development").lower() == "production"


def cookie_kwargs(max_age: int | None = None) -> dict:
    """Defaults seguros para cookies de sessão (httponly, samesite strict)."""
    kw = {
        "httponly": True,
        "samesite": "strict",
        "secure": is_production(),
        "path": "/",
    }
    if max_age is not None:
        kw["max_age"] = max_age
    return kw


def generate_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def _path_is_exempt(path: str) -> bool:
    if path in CSRF_BYPASS_PATHS:
        return True
    return any(path.startswith(p) for p in CSRF_BYPASS_PREFIXES)


def _parse_cookies(header_value: str) -> dict:
    cookies = {}
    for pair in header_value.split(";"):
        pair = pair.strip()
        if "=" in pair:
            k, v = pair.split("=", 1)
            cookies[k.strip()] = v.strip()
    return cookies


async def _read_body(receive: Receive) -> bytes:
    body = b""
    while True:
        message = await receive()
        body += message.get("body", b"")
        if not message.get("more_body", False):
            break
    return body


class CSRFMiddleware:
    """Double-submit cookie CSRF protection at ASGI level.

    Reads/sets a non-HttpOnly cookie `csrf-token` so JS can read it for
    `X-CSRF-Token` header. HTML forms can also send `_csrf` form field.
    For unsafe methods, validates header OR form against cookie via
    constant-time compare.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method = scope["method"]
        path = scope["path"]

        headers = Headers(scope=scope)
        cookies = _parse_cookies(headers.get("cookie", ""))
        cookie_token = cookies.get(CSRF_COOKIE, "")

        # Token a expor para templates/handlers:
        #   - se cookie já existe, reusa (browser already has it)
        #   - senão, gera novo e seta no response
        token_for_state = cookie_token if cookie_token else generate_csrf_token()
        must_set_cookie = not cookie_token

        # Bypass safe methods e paths isentos (mas ainda seta cookie em GET)
        if method in SAFE_METHODS or _path_is_exempt(path):
            await self._dispatch(scope, receive, send, token_for_state, must_set_cookie)
            return

        # Unsafe method: valida CSRF
        submitted_token = headers.get(CSRF_HEADER_NAME, "")

        body_bytes = b""
        body_consumed = False
        if not submitted_token:
            content_type = headers.get("content-type", "")
            if "application/x-www-form-urlencoded" in content_type:
                body_bytes = await _read_body(receive)
                body_consumed = True
                parsed = parse_qs(body_bytes.decode("utf-8", errors="replace"))
                submitted_token = parsed.get(CSRF_FORM_FIELD, [""])[0]
            # multipart/form-data: header path only — JS deve usar X-CSRF-Token

        if (
            not cookie_token
            or not submitted_token
            or not secrets.compare_digest(cookie_token, submitted_token)
        ):
            response = JSONResponse(
                {"detail": "CSRF token inválido ou ausente."},
                status_code=403,
            )
            await response(scope, receive, send)
            return

        # CSRF ok — replay body se foi consumido
        if body_consumed:
            replayed = False

            async def replay_receive() -> dict:
                nonlocal replayed
                if not replayed:
                    replayed = True
                    return {"type": "http.request", "body": body_bytes, "more_body": False}
                return {"type": "http.disconnect"}

            await self._dispatch(scope, replay_receive, send, token_for_state, must_set_cookie)
        else:
            await self._dispatch(scope, receive, send, token_for_state, must_set_cookie)

    async def _dispatch(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
        csrf_token: str,
        must_set_cookie: bool,
    ) -> None:
        """Injeta token em scope (key dedicada) e Set-Cookie quando necessário.

        Não usamos scope["state"] porque o FastAPI pode populá-la como dict
        (não como starlette.datastructures.State), o que quebra acesso via
        request.state.csrf_token. Key dedicada no scope é simples e estável.
        """
        scope["agroboard_csrf_token"] = csrf_token

        if not must_set_cookie:
            await self.app(scope, receive, send)
            return

        cookie_parts = [
            f"{CSRF_COOKIE}={csrf_token}",
            "Path=/",
            "SameSite=Strict",
            f"Max-Age={60 * 60 * 24 * 7}",
        ]
        if is_production():
            cookie_parts.append("Secure")
        # NOT HttpOnly: double-submit needs JS-readable cookie.
        set_cookie_value = "; ".join(cookie_parts)

        async def send_wrapper(message: dict) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.append("set-cookie", set_cookie_value)
            await send(message)

        await self.app(scope, receive, send_wrapper)


def get_csrf_token(request) -> str:
    """Retorna token do scope (populado pela CSRFMiddleware)."""
    return request.scope.get("agroboard_csrf_token", "")


# Alias compat: módulo antigo expunha `csrf_middleware` como função decorada.
# Mantido só para detectar callers ainda usando o nome legacy via grep.
csrf_middleware = CSRFMiddleware
