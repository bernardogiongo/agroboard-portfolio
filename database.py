"""SQLite database — schema e helpers (versão vitrine)."""

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from loguru import logger

DB_PATH = Path(os.getenv("DB_PATH", "data/agroboard.db"))


def get_conn() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


@contextmanager
def db():
    conn = get_conn()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    name TEXT,
    active INTEGER DEFAULT 1,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    user_agent TEXT,
    ip TEXT,
    created_at TEXT DEFAULT (datetime('now','localtime')),
    last_seen TEXT DEFAULT (datetime('now','localtime'))
);

CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_sessions_last_seen ON sessions(last_seen);

CREATE TABLE IF NOT EXISTS properties (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id INTEGER NOT NULL REFERENCES users(id),
    name TEXT NOT NULL,
    total_ha REAL,
    state TEXT,
    city TEXT,
    notes TEXT,
    active INTEGER DEFAULT 1,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS crops (
    id   TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    sack_kg REAL DEFAULT 60
);

CREATE TABLE IF NOT EXISTS harvests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_id INTEGER REFERENCES users(id),
    crop_id TEXT NOT NULL REFERENCES crops(id),
    field_name TEXT,
    area_ha REAL NOT NULL,
    year INTEGER NOT NULL,
    year_end INTEGER,
    season TEXT,
    planned_sacks_ha REAL,
    actual_sacks_ha REAL,
    status TEXT DEFAULT 'planejada',
    notes TEXT,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS grain_prices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    crop_id TEXT NOT NULL REFERENCES crops(id),
    price_per_sack REAL,
    state TEXT,
    reference_date TEXT NOT NULL,
    source TEXT DEFAULT 'MERCADO',
    created_at TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS price_alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_id INTEGER REFERENCES users(id),
    crop_id TEXT NOT NULL,
    target_price REAL NOT NULL,
    direction TEXT NOT NULL,
    phone TEXT NOT NULL,
    active INTEGER DEFAULT 1,
    triggered_at TEXT,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS warehouse_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_id INTEGER REFERENCES users(id),
    crop_id TEXT NOT NULL REFERENCES crops(id),
    harvest_id INTEGER REFERENCES harvests(id),
    quantity_sacks REAL NOT NULL,
    moisture_pct REAL,
    impurities_pct REAL,
    origin TEXT,
    entry_date TEXT NOT NULL,
    notes TEXT,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS warehouse_exits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_id INTEGER REFERENCES users(id),
    crop_id TEXT NOT NULL REFERENCES crops(id),
    harvest_id INTEGER REFERENCES harvests(id),
    quantity_sacks REAL NOT NULL,
    price_per_sack REAL,
    buyer TEXT,
    exit_date TEXT NOT NULL,
    document_id INTEGER REFERENCES documents(id),
    notes TEXT,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_id INTEGER REFERENCES users(id),
    type TEXT NOT NULL,
    filename TEXT,
    media_url TEXT,
    file_path TEXT,
    phone_from TEXT,
    raw_text TEXT,
    extracted_data TEXT,
    processed INTEGER DEFAULT 0,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS production_costs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_id INTEGER REFERENCES users(id),
    harvest_id INTEGER REFERENCES harvests(id),
    category TEXT NOT NULL,
    description TEXT NOT NULL,
    supplier TEXT,
    quantity REAL,
    unit TEXT,
    unit_price REAL,
    total_value REAL NOT NULL,
    cost_date TEXT NOT NULL,
    document_id INTEGER REFERENCES documents(id),
    notes TEXT,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS applications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_id INTEGER NOT NULL REFERENCES users(id),
    harvest_id INTEGER NOT NULL REFERENCES harvests(id),
    app_date TEXT NOT NULL,
    kind TEXT NOT NULL,
    product TEXT NOT NULL,
    dose_per_ha REAL NOT NULL,
    unit TEXT NOT NULL,
    area_ha REAL NOT NULL,
    total_qty REAL NOT NULL,
    operator TEXT,
    withdrawal_days INTEGER,
    notes TEXT,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_applications_tenant_harvest ON applications(tenant_id, harvest_id, app_date);

CREATE TABLE IF NOT EXISTS credit_lines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    institution TEXT,
    type TEXT,
    program TEXT,
    annual_rate_pct REAL,
    max_value REAL,
    grace_period_months INTEGER,
    term_months INTEGER,
    description TEXT,
    requirements TEXT,
    active INTEGER DEFAULT 1,
    updated_at TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS credits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_id INTEGER REFERENCES users(id),
    credit_line_id INTEGER REFERENCES credit_lines(id),
    harvest_id INTEGER REFERENCES harvests(id),
    annual_cost_harvest_id INTEGER REFERENCES harvests(id),
    description TEXT NOT NULL,
    institution TEXT,
    value REAL NOT NULL,
    annual_rate_pct REAL,
    payment_frequency TEXT DEFAULT 'monthly',
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    total_installments INTEGER,
    installment_value REAL,
    next_payment_date TEXT,
    next_payment_value REAL,
    status TEXT DEFAULT 'ativo',
    notes TEXT,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS credit_installments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    credit_id INTEGER NOT NULL REFERENCES credits(id),
    installment_number INTEGER,
    harvest_id INTEGER REFERENCES harvests(id),
    due_date TEXT NOT NULL,
    value REAL NOT NULL,
    paid INTEGER DEFAULT 0,
    paid_date TEXT,
    paid_value REAL,
    production_cost_id INTEGER REFERENCES production_costs(id)
);
"""

SEED_CROPS = [
    ("soja",     "Soja",     60),
    ("milho",    "Milho",    60),
    ("gergelim", "Gergelim", 30),
    ("milheto",  "Milheto",  50),
]

SEED_CREDIT_LINES = [
    ("PRONAF Custeio", "Banco do Brasil / Sicredi", "custeio", "PRONAF",
     3.0, 250000, 0, 12,
     "Crédito para agricultores familiares — custeio de safra",
     "DAP ativa, imóvel rural até 4 módulos fiscais"),
    ("PRONAF Investimento", "Banco do Brasil / BNB", "investimento", "PRONAF",
     3.0, 165000, 6, 96,
     "Máquinas, equipamentos e infraestrutura",
     "DAP ativa"),
    ("PRONAMP Custeio", "Banco do Brasil", "custeio", "PRONAMP",
     6.0, 1500000, 0, 12,
     "Médios produtores — custeio de safra",
     "Renda bruta anual até R$ 2,4 milhões"),
    ("FCO Rural Investimento", "Banco do Brasil", "investimento", "FCO Rural",
     7.0, 5000000, 12, 120,
     "Centro-Oeste: máquinas e infraestrutura rural",
     "Imóvel na região Centro-Oeste"),
    ("ABC+ Plantio Direto", "Banco do Brasil / BNDES", "investimento", "ABC+",
     8.5, 5000000, 6, 96,
     "Práticas sustentáveis: plantio direto, fixação biológica",
     "Projeto técnico aprovado"),
    ("Custeio Soja/Milho BB", "Banco do Brasil", "custeio", "LCA/LCE",
     10.5, 3000000, 0, 12,
     "Custeio safra soja e milho para médios e grandes",
     "Cadastro rural ativo"),
]


def init_db():
    with db() as conn:
        conn.executescript(SCHEMA)

        conn.executemany(
            "INSERT OR IGNORE INTO crops(id, name, sack_kg) VALUES(?,?,?)",
            SEED_CROPS,
        )

        existing_lines = conn.execute("SELECT COUNT(*) FROM credit_lines").fetchone()[0]
        if existing_lines == 0:
            conn.executemany(
                """INSERT INTO credit_lines
                   (name,institution,type,program,annual_rate_pct,max_value,
                    grace_period_months,term_months,description,requirements)
                   VALUES(?,?,?,?,?,?,?,?,?,?)""",
                SEED_CREDIT_LINES,
            )

        # Schema migrations — silent if column already exists
        for migration in [
            "ALTER TABLE harvests ADD COLUMN year_end INTEGER",
            "ALTER TABLE harvests ADD COLUMN tenant_id INTEGER REFERENCES users(id)",
            "ALTER TABLE harvests ADD COLUMN property_id INTEGER REFERENCES properties(id)",
            "ALTER TABLE credits ADD COLUMN harvest_id INTEGER REFERENCES harvests(id)",
            "ALTER TABLE credits ADD COLUMN annual_cost_harvest_id INTEGER REFERENCES harvests(id)",
            "ALTER TABLE credits ADD COLUMN payment_frequency TEXT DEFAULT 'monthly'",
            "ALTER TABLE credits ADD COLUMN tenant_id INTEGER REFERENCES users(id)",
            "ALTER TABLE credit_installments ADD COLUMN installment_number INTEGER",
            "ALTER TABLE credit_installments ADD COLUMN harvest_id INTEGER REFERENCES harvests(id)",
            "ALTER TABLE credit_installments ADD COLUMN production_cost_id INTEGER REFERENCES production_costs(id)",
            "ALTER TABLE documents ADD COLUMN file_path TEXT",
            "ALTER TABLE grain_prices DROP COLUMN price_per_ton",
            "ALTER TABLE documents ADD COLUMN tenant_id INTEGER REFERENCES users(id)",
            "ALTER TABLE price_alerts ADD COLUMN tenant_id INTEGER REFERENCES users(id)",
            "ALTER TABLE warehouse_entries ADD COLUMN tenant_id INTEGER REFERENCES users(id)",
            "ALTER TABLE warehouse_entries ADD COLUMN property_id INTEGER REFERENCES properties(id)",
            "ALTER TABLE warehouse_exits ADD COLUMN tenant_id INTEGER REFERENCES users(id)",
            "ALTER TABLE production_costs ADD COLUMN tenant_id INTEGER REFERENCES users(id)",
        ]:
            try:
                conn.execute(migration)
            except Exception:
                pass

        for backfill in [
            "UPDATE credits SET payment_frequency='monthly' WHERE payment_frequency IS NULL",
            "UPDATE credit_installments SET installment_number=id WHERE installment_number IS NULL",
            """UPDATE credit_installments
               SET harvest_id=(
                 SELECT pc.harvest_id FROM production_costs pc
                 WHERE pc.id=credit_installments.production_cost_id
               )
               WHERE harvest_id IS NULL AND production_cost_id IS NOT NULL""",
        ]:
            try:
                conn.execute(backfill)
            except Exception:
                pass

        # Seed initial grain prices if table is empty
        price_count = conn.execute("SELECT COUNT(*) FROM grain_prices").fetchone()[0]
        if price_count == 0:
            from datetime import date
            today = date.today().isoformat()
            conn.executemany(
                "INSERT INTO grain_prices(crop_id, price_per_sack, state, reference_date, source) VALUES(?,?,?,?,'REF')",
                [
                    ("soja",     106.0, "MT", today),
                    ("milho",     49.0, "MT", today),
                    ("gergelim",  88.0, "MT", today),
                    ("milheto",   22.0, "MT", today),
                ],
            )
            logger.info("Preços de referência inseridos — atualize via mercado para valores reais")

    logger.info("Database inicializado em {}", DB_PATH)
