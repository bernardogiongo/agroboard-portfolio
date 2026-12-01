"""Dados de demonstração — 100% FICTÍCIOS.

Todas as fazendas, talhões, valores, fornecedores e compradores abaixo foram
inventados para a versão pública. Nada aqui vem de dados reais de produtores.
"""

import os
from datetime import date, timedelta

from loguru import logger

from auth import hash_password
from database import db


def _d(days: int) -> str:
    return (date.today() + timedelta(days=days)).isoformat()


def seed_if_empty() -> bool:
    """Cria o usuário demo e dados de exemplo se o banco ainda não tem usuários."""
    with db() as conn:
        if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] > 0:
            return False

        email = os.getenv("DEMO_EMAIL", "demo@agroboard.example")
        password = os.getenv("DEMO_PASSWORD", "demo12345")
        uid = conn.execute(
            "INSERT INTO users (email, password_hash, name) VALUES (?,?,?)",
            (email, hash_password(password), "Produtor Demo"),
        ).lastrowid

        # --- Propriedades fictícias
        props = {}
        for key, name, ha, uf, city in [
            ("a", "Fazenda Exemplo Boa Vista", 1200.0, "MT", "Cidade Exemplo A"),
            ("b", "Sítio Modelo Três Irmãos", 380.0, "GO", "Cidade Exemplo B"),
            ("c", "Fazenda Demonstração Horizonte", 860.0, "MS", "Cidade Exemplo C"),
        ]:
            props[key] = conn.execute(
                "INSERT INTO properties (owner_id, name, total_ha, state, city) VALUES (?,?,?,?,?)",
                (uid, name, ha, uf, city),
            ).lastrowid

        # --- Safras (talhões)
        year = date.today().year
        harvest_rows = [
            # key, crop, talhão, ha, ano, ano_fim, season, meta sc/ha, real sc/ha, status, prop
            ("soja_a", "soja", "Talhão A1", 420.0, year - 1, year, "verão", 68.0, 71.5, "colhida", "a"),
            ("milho_a", "milho", "Talhão A2", 300.0, year, year, "safrinha", 110.0, None, "em_andamento", "a"),
            ("soja_b", "soja", "Talhão B1", 150.0, year - 1, year, "verão", 65.0, 66.0, "colhida", "b"),
            ("soja_c", "soja", "Talhão C1", 500.0, year, year + 1, "verão", 70.0, None, "planejada", "c"),
        ]
        hv = {}
        for key, crop, field, ha, y, y2, season, meta, real, status, p in harvest_rows:
            hv[key] = conn.execute(
                """INSERT INTO harvests (tenant_id, crop_id, field_name, area_ha, year, year_end, season,
                       planned_sacks_ha, actual_sacks_ha, status, property_id)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (uid, crop, field, ha, y, y2, season, meta, real, status, props[p]),
            ).lastrowid

        # --- Custos de produção (valores inventados)
        costs = [
            ("soja_a", "sementes", "Semente de soja (cultivar exemplo)", "Fornecedor Exemplo 1", 420, "ha", 310.0, -300),
            ("soja_a", "fertilizantes", "Adubo NPK 02-20-18", "Fornecedor Exemplo 2", 252, "t", 3400.0, -295),
            ("soja_a", "defensivos", "Herbicida pós-emergente", "Fornecedor Exemplo 3", 420, "ha", 95.0, -270),
            ("soja_a", "defensivos", "Fungicida (2 aplicações)", "Fornecedor Exemplo 3", 840, "ha", 88.0, -230),
            ("soja_a", "maquinario", "Combustível e manutenção", "Posto Exemplo", 1, "un", 62000.0, -210),
            ("soja_a", "servicos", "Colheita terceirizada", "Serviços Exemplo", 420, "ha", 180.0, -150),
            ("milho_a", "sementes", "Semente de milho híbrido", "Fornecedor Exemplo 1", 300, "ha", 740.0, -120),
            ("milho_a", "fertilizantes", "Ureia (cobertura)", "Fornecedor Exemplo 2", 60, "t", 3100.0, -90),
            ("milho_a", "defensivos", "Inseticida lagarta", "Fornecedor Exemplo 3", 300, "ha", 70.0, -70),
            ("soja_b", "sementes", "Semente de soja", "Fornecedor Exemplo 1", 150, "ha", 305.0, -290),
            ("soja_b", "fertilizantes", "Adubo NPK", "Fornecedor Exemplo 2", 90, "t", 3350.0, -285),
            ("soja_b", "financeiro", "Juros de custeio", "Banco Exemplo", 1, "un", 18500.0, -100),
            ("soja_c", "fertilizantes", "Calcário (calagem)", "Fornecedor Exemplo 2", 800, "t", 120.0, -20),
        ]
        for hk, cat, desc, sup, qty, unit, price, off in costs:
            conn.execute(
                """INSERT INTO production_costs (tenant_id, harvest_id, category, description, supplier,
                       quantity, unit, unit_price, total_value, cost_date)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (uid, hv[hk], cat, desc, sup, qty, unit, price, round(qty * price, 2), _d(off)),
            )

        # --- Armazém: entradas (colheita) e saídas (vendas)
        conn.execute(
            """INSERT INTO warehouse_entries (tenant_id, crop_id, harvest_id, quantity_sacks,
                   moisture_pct, impurities_pct, origin, entry_date, property_id)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (uid, "soja", hv["soja_a"], 30030, 13.0, 0.8, "Talhão A1", _d(-140), props["a"]),
        )
        conn.execute(
            """INSERT INTO warehouse_entries (tenant_id, crop_id, harvest_id, quantity_sacks,
                   moisture_pct, impurities_pct, origin, entry_date, property_id)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (uid, "soja", hv["soja_b"], 9900, 12.8, 0.6, "Talhão B1", _d(-135), props["b"]),
        )
        for crop, hk, qty, price, buyer, off in [
            ("soja", "soja_a", 18000, 118.0, "Comprador Exemplo S/A", -110),
            ("soja", "soja_a", 6000, 121.5, "Cooperativa Exemplo", -60),
            ("soja", "soja_b", 5000, 117.0, "Comprador Exemplo S/A", -95),
        ]:
            conn.execute(
                """INSERT INTO warehouse_exits (tenant_id, crop_id, harvest_id, quantity_sacks,
                       price_per_sack, buyer, exit_date)
                   VALUES (?,?,?,?,?,?,?)""",
                (uid, crop, hv[hk], qty, price, buyer, _d(off)),
            )

        # --- Aplicações por talhão
        for hk, off, kind, product, dose, unit, ha, op, wd in [
            ("milho_a", -75, "inseticida", "Inseticida exemplo X", 0.15, "L", 300.0, "Operador Exemplo", 21),
            ("milho_a", -50, "adubacao_cobertura", "Ureia", 200.0, "kg", 300.0, "Operador Exemplo", None),
            ("milho_a", -30, "fungicida", "Fungicida exemplo Y", 0.4, "L", 300.0, "Operador Exemplo", 30),
            ("soja_c", -15, "calagem", "Calcário dolomítico", 2.0, "t", 500.0, "Operador Exemplo", None),
        ]:
            conn.execute(
                """INSERT INTO applications (tenant_id, harvest_id, app_date, kind, product, dose_per_ha,
                       unit, area_ha, total_qty, operator, withdrawal_days)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (uid, hv[hk], _d(off), kind, product, dose, unit, ha, round(dose * ha, 2), op, wd),
            )

        # --- Crédito rural ativo (fictício) com parcelas
        line_id = conn.execute("SELECT id FROM credit_lines ORDER BY id LIMIT 1").fetchone()
        total, n = 240000.0, 4
        inst = round(total / n, 2)
        credit_id = conn.execute(
            """INSERT INTO credits (tenant_id, credit_line_id, harvest_id, description, institution, value,
                   annual_rate_pct, payment_frequency, start_date, end_date, total_installments,
                   installment_value, next_payment_date, next_payment_value, status)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (uid, line_id[0] if line_id else None, hv["milho_a"], "Custeio safrinha (exemplo)",
             "Banco Exemplo", total, 8.0, "quarterly", _d(-120), _d(240), n, inst, _d(30), inst, "ativo"),
        ).lastrowid
        for i, off in enumerate([-30, 30, 120, 240], start=1):
            paid = 1 if off < 0 else 0
            conn.execute(
                """INSERT INTO credit_installments (credit_id, installment_number, harvest_id, due_date,
                       value, paid, paid_date, paid_value)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (credit_id, i, hv["milho_a"], _d(off), inst, paid, _d(off) if paid else None, inst if paid else None),
            )

        # --- Alerta de preço (fictício; telefone de exemplo)
        conn.execute(
            """INSERT INTO price_alerts (tenant_id, crop_id, target_price, direction, phone)
               VALUES (?,?,?,?,?)""",
            (uid, "soja", 125.0, "above", "+5500000000000"),
        )

    logger.info("Dados de demonstração criados (usuário {})", email)
    return True
