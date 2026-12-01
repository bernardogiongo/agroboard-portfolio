"""Preços de grãos via scraping Notícias Agrícolas (soja/milho) e cache para culturas nicho."""

import httpx
from html.parser import HTMLParser
from datetime import date, timedelta
from loguru import logger
from database import db

# Culturas com página no Notícias Agrícolas
_NA_SLUGS = {"soja": "soja", "milho": "milho"}
_NA_BASE = "https://www.noticiasagricolas.com.br/cotacoes"


async def fetch_prices(state: str = "MT") -> dict[str, float | None]:
    """
    Busca preços de soja e milho via Notícias Agrícolas filtrado por estado.
    Gergelim e milheto usam apenas cache (atualização manual).
    """
    prices: dict[str, float | None] = {}
    today = date.today().isoformat()

    for crop_id in ["soja", "milho", "gergelim", "milheto"]:
        slug = _NA_SLUGS.get(crop_id)
        if slug:
            price = await _scrape_na(slug, state)
            if price:
                _save_price(crop_id, price, state, today)
                logger.info("NA {} {} → R$ {:.2f}/sc", state, crop_id, price)
            else:
                price = _get_cached_price(crop_id)
                logger.warning("NA falhou para {} ({}) — usando cache", crop_id, state)
        else:
            price = _get_cached_price(crop_id)
        prices[crop_id] = price

    return prices


async def _scrape_na(crop_slug: str, state: str) -> float | None:
    """Scrape tabela de praças do Notícias Agrícolas e filtra pelo estado."""
    url = f"{_NA_BASE}/{crop_slug}"
    try:
        async with httpx.AsyncClient(
            timeout=20,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
        ) as client:
            resp = await client.get(url)
            resp.raise_for_status()

        state_prices = _parse_price_table(resp.text, state)
        if state_prices:
            return round(sum(state_prices) / len(state_prices), 2)
        # Fallback: média nacional
        all_prices = _parse_price_table(resp.text, state=None)
        if all_prices:
            return round(sum(all_prices) / len(all_prices), 2)
    except Exception as exc:
        logger.warning("Scraping NA {} falhou: {}", crop_slug, exc)
    return None


def _parse_price_table(html: str, state: str | None) -> list[float]:
    """Extrai preços da tabela Praça | Preço, filtrando por estado se fornecido."""

    class _RowParser(HTMLParser):
        def __init__(self):
            super().__init__()
            self.rows: list[list[str]] = []
            self._row: list[str] = []
            self._cell = ""
            self._depth = 0

        def handle_starttag(self, tag, attrs):
            if tag == "tr":
                self._row = []
            if tag in ("td", "th"):
                self._depth += 1
                self._cell = ""

        def handle_data(self, data):
            if self._depth > 0:
                self._cell += data.strip()

        def handle_endtag(self, tag):
            if tag in ("td", "th"):
                self._depth -= 1
                if self._depth == 0:
                    self._row.append(self._cell)
            if tag == "tr" and len(self._row) >= 2:
                self.rows.append(self._row[:])

    parser = _RowParser()
    parser.feed(html)

    # Fontes de bolsa/futuros que não representam preço spot R$/sc
    EXCLUDED = {"bcsp", "bolsa", "cbot", "chicago", "bvmf", "b3"}

    prices = []
    for row in parser.rows:
        location, price_str = row[0], row[1]
        loc_lower = location.lower()
        if any(ex in loc_lower for ex in EXCLUDED):
            continue
        if state and f"/{state}" not in location:
            continue
        try:
            price = float(price_str.replace(".", "").replace(",", "."))
            if 50 < price < 500:  # faixa realista R$/sc para grãos brasileiros
                prices.append(price)
        except ValueError:
            pass
    return prices


def _save_price(crop_id: str, price: float, state: str, ref_date: str):
    with db() as conn:
        existing = conn.execute(
            """SELECT id FROM grain_prices
               WHERE crop_id=? AND state=? AND reference_date=? AND source='NA'
               ORDER BY id DESC LIMIT 1""",
            (crop_id, state, ref_date),
        ).fetchone()
        if existing:
            conn.execute(
                "UPDATE grain_prices SET price_per_sack=?, created_at=datetime('now','localtime') WHERE id=?",
                (price, existing["id"]),
            )
            return
        conn.execute(
            """INSERT INTO grain_prices (crop_id, price_per_sack, state, reference_date, source)
               VALUES (?,?,?,?,'NA')""",
            (crop_id, price, state, ref_date),
        )


def _get_cached_price(crop_id: str) -> float | None:
    with db() as conn:
        row = conn.execute(
            """SELECT price_per_sack FROM grain_prices
               WHERE crop_id=? ORDER BY reference_date DESC, id DESC LIMIT 1""",
            (crop_id,),
        ).fetchone()
        return row[0] if row else None


async def get_price_history(crop_id: str, days: int = 30) -> list[dict]:
    since = (date.today() - timedelta(days=days)).isoformat()
    with db() as conn:
        rows = conn.execute(
            """SELECT gp.reference_date, gp.price_per_sack, gp.state
               FROM grain_prices gp
               JOIN (
                 SELECT reference_date, MAX(id) AS id
                 FROM grain_prices
                 WHERE crop_id=? AND reference_date>=?
                 GROUP BY reference_date
               ) latest ON latest.id=gp.id
               ORDER BY gp.reference_date ASC""",
            (crop_id, since),
        ).fetchall()
    return [dict(r) for r in rows]


async def check_price_alerts(prices: dict[str, float | None]):
    """Marca alertas como disparados quando o preço-alvo é atingido (notificação omitida na versão pública)."""
    with db() as conn:
        alerts = conn.execute("SELECT * FROM price_alerts WHERE active=1").fetchall()

    for alert in alerts:
        crop_id = alert["crop_id"]
        current = prices.get(crop_id)
        if current is None:
            continue
        triggered = (
            (alert["direction"] == "above" and current >= alert["target_price"]) or
            (alert["direction"] == "below" and current <= alert["target_price"])
        )
        if triggered:
            label = "atingiu ou passou de" if alert["direction"] == "above" else "caiu abaixo de"
            msg = (
                f"🌾 *Alerta de Preço AgroBoard*\n\n"
                f"{crop_id.capitalize()} {label} R$ {alert['target_price']:.2f}/sc\n"
                f"Preço atual: *R$ {current:.2f}/sc*"
            )
            # envio de notificação omitido na versão pública
            logger.info("Alerta de preço atingido (notificação omitida): {}", " ".join(msg.split()))
            with db() as conn:
                conn.execute(
                    "UPDATE price_alerts SET active=0, triggered_at=datetime('now','localtime') WHERE id=?",
                    (alert["id"],),
                )
            logger.info("Alerta {} disparado", alert["id"])
