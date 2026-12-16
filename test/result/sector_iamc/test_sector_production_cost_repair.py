# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

"""Repair cost (process_repair_cost_in_euro) in the sector production cost and its breakdown."""

from __future__ import annotations

import sqlite3
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pandas as pd
import pytest

from result.sector_iamc import sector_production_cost_attributor as attributor_module
from result.sector_iamc import sector_production_cost_breakdown as breakdown_module
from result.sector_iamc.model_years import optional_year_columns_sql
from result.sector_iamc.sector_production_cost_attributor import SectorProductionCostAttributor
from result.sector_iamc.sector_production_cost_breakdown import REPAIR, SectorProductionCostBreakdown

if TYPE_CHECKING:
    from pathlib import Path

PRODUCT_ID = 7
COLUMNS = 'id_scenario INTEGER, id_region INTEGER, id_production_unit INTEGER, id_process INTEGER, '
COLUMNS += 'id_energy_carrier INTEGER, id_product INTEGER, id_by_product INTEGER'
REPAIR_TABLE = 'process_repair_cost_in_euro'


def _all_cost_tables() -> set[str]:
    tables = {
        *attributor_module.PROCESS_LEVEL_COST_TABLES,
        *attributor_module.PRODUCTION_UNIT_LEVEL_COST_TABLES,
        *attributor_module.PROCESS_LEVEL_COST_CREDIT_TABLES,
        'production_unit_by_product_sell_gain_in_euro',
    }
    tables.update(table for table, *_ in breakdown_module.PROCESS_LEVEL_TABLES)
    tables.update(table for table, *_ in breakdown_module.UNIT_LEVEL_TABLES)
    return tables


def _insert(conn: sqlite3.Connection, table: str, scenario: int, process: int, y2025: float, y2030: float) -> None:
    conn.execute(
        f'INSERT INTO {table} (id_scenario, id_region, id_production_unit, id_process, id_product, Y2025, Y2030) '
        'VALUES (?, 1, 10, ?, ?, ?, ?)',
        (scenario, process, PRODUCT_ID, y2025, y2030),
    )


def _build_database(path: Path, repair_columns: str | None) -> Path:
    """Output DB with annuity 100/200 and production 10/10 t; repair table only if repair_columns is given."""
    with sqlite3.connect(path) as conn:
        for table in sorted(_all_cost_tables() | {'process_product_production_in_t'}):
            conn.execute(f'CREATE TABLE {table} ({COLUMNS}, Y2025 REAL, Y2030 REAL)')
        conn.execute('CREATE TABLE id_product (id INTEGER, name TEXT)')
        conn.execute('CREATE TABLE id_by_product (id INTEGER, name TEXT)')
        _insert(conn, 'process_product_production_in_t', 1, 3, 10.0, 10.0)
        _insert(conn, 'process_annuity_on_investment_in_euro', 1, 3, 100.0, 200.0)
        if repair_columns is not None:
            conn.execute(f'CREATE TABLE {REPAIR_TABLE} ({COLUMNS}, {repair_columns})')
            if 'Y2030' in repair_columns:
                _insert(conn, REPAIR_TABLE, 1, 3, 0.0, 50.0)
                _insert(conn, REPAIR_TABLE, 2, 3, 999.0, 999.0)  # other scenario must not leak in
            else:
                conn.execute(
                    f'INSERT INTO {REPAIR_TABLE} (id_scenario, id_region, id_production_unit, id_process, Y2025) '
                    'VALUES (1, 1, 10, 3, 30.0)'
                )
    return path


def _production_cost(database_path: Path) -> dict[int, float]:
    rows = SectorProductionCostAttributor([PRODUCT_ID]).attribute_production_cost(database_path, 1)
    return {row.year: row.cost_in_euro for row in rows}


def test_production_cost_includes_repair_cost(tmp_path: Path) -> None:
    database_path = _build_database(tmp_path / 'output.sqlite', 'Y2025 REAL, Y2030 REAL')

    assert _production_cost(database_path) == {2025: pytest.approx(100.0), 2030: pytest.approx(250.0)}


def test_production_cost_unchanged_without_repair_table(tmp_path: Path) -> None:
    database_path = _build_database(tmp_path / 'output.sqlite', None)

    assert _production_cost(database_path) == {2025: pytest.approx(100.0), 2030: pytest.approx(200.0)}


def test_production_cost_treats_missing_repair_year_column_as_zero(tmp_path: Path) -> None:
    database_path = _build_database(tmp_path / 'output.sqlite', 'Y2025 REAL')

    assert _production_cost(database_path) == {2025: pytest.approx(130.0), 2030: pytest.approx(200.0)}


def _breakdown_costs(database_path: Path):
    breakdown = SectorProductionCostBreakdown.__new__(SectorProductionCostBreakdown)
    breakdown._config = SimpleNamespace(co2_transport_storage_by_product_ids=())
    breakdown._year_columns = ['Y2025', 'Y2030']
    costs, _names = breakdown._read_costs(database_path, 1)
    return {(row.component, row.year): row.value for row in costs.itertuples(index=False)}, costs


def test_breakdown_reads_repair_cost_as_own_process_level_component(tmp_path: Path) -> None:
    database_path = _build_database(tmp_path / 'output.sqlite', 'Y2025 REAL, Y2030 REAL')

    values, costs = _breakdown_costs(database_path)

    assert values == {('Capex', 2025): 100.0, ('Capex', 2030): 200.0, (REPAIR, 2030): 50.0}
    # Booked on its process like the annuity, so the by-technology split follows the process technology.
    assert set(costs.loc[costs['component'] == REPAIR, 'id_process']) == {3}


def test_breakdown_unchanged_without_repair_table(tmp_path: Path) -> None:
    database_path = _build_database(tmp_path / 'output.sqlite', None)

    values, _costs = _breakdown_costs(database_path)

    assert values == {('Capex', 2025): 100.0, ('Capex', 2030): 200.0}


def test_breakdown_to_rows_adds_repair_to_total() -> None:
    allocated = pd.DataFrame(
        [
            (1, PRODUCT_ID, 2030, 'Capex', '', -1, 200.0),
            (1, PRODUCT_ID, 2030, REPAIR, '', -1, 50.0),
        ],
        columns=['id_region', 'id_product', 'year', 'component', 'sub_kind', 'sub_id', 'cost'],
    )
    output = pd.DataFrame([(1, PRODUCT_ID, 2030, 10.0)], columns=['id_region', 'id_product', 'year', 'output_t'])

    rows = SectorProductionCostBreakdown._to_rows(allocated, output, {}, by_technology=False)

    assert {row.component: row.cost_in_euro for row in rows} == {'Capex': 200.0, REPAIR: 50.0, 'Total': 250.0}


def test_optional_year_columns_sql(tmp_path: Path) -> None:
    with sqlite3.connect(tmp_path / 'output.sqlite') as conn:
        conn.execute(f'CREATE TABLE {REPAIR_TABLE} (id_scenario INTEGER, Y2025 REAL)')

        assert optional_year_columns_sql(conn, 'not_there', ['Y2025']) is None
        assert optional_year_columns_sql(conn, REPAIR_TABLE, ['Y2025', 'Y2030']) == 'Y2025, 0.0 AS Y2030'
