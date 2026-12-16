# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

"""Investments only count for units of the sector that produce the sector's product."""

import dataclasses
import sqlite3
from contextlib import closing

import pandas as pd
import pytest

from result.ammonia_methanol_iamc.ammonia_methanol_technology import AMMONIA_METHANOL_SECTOR_CONFIG, METHANOL_PRODUCT_ID
from result.sector_iamc.sector_technology_attributor import SectorTechnologyAttributor

METHANOL_UNIT = 4004278
CRACKER_UNIT = 7910035
METHANOL_SYNTHESIS = 5411
METHANOL_TO_PRODUCT = 5460


def _write(connection, table, rows):
    pd.DataFrame(rows).to_sql(table, connection, index=False)


@pytest.fixture
def database_path(tmp_path):
    """A methanol unit selling methanol and a steam cracker running methanol synthesis for MtO."""
    path = tmp_path / 'output.sqlite'
    methanol = {'id_scenario': 1, 'id_region': 9, 'id_production_unit': METHANOL_UNIT}
    cracker = {'id_scenario': 1, 'id_region': 9, 'id_production_unit': CRACKER_UNIT}
    with closing(sqlite3.connect(path)) as connection, connection:
        _write(
            connection,
            'production_unit',
            [
                {'id_production_unit': METHANOL_UNIT, 'id_site': 1, 'id_sector': 503},
                {'id_production_unit': CRACKER_UNIT, 'id_site': 2, 'id_sector': 501},
            ],
        )
        _write(
            connection,
            'process_product_production_in_t',
            [{**methanol, 'id_process': METHANOL_TO_PRODUCT, 'id_product': METHANOL_PRODUCT_ID, 'Y2025': 1.0}],
        )
        _write(
            connection,
            'process_execution_count',
            [
                {**methanol, 'id_process': METHANOL_SYNTHESIS, 'Y2025': 1.0},
                {**cracker, 'id_process': METHANOL_SYNTHESIS, 'Y2025': 1.0},
            ],
        )
        _write(
            connection,
            'process_investment_in_euro',
            [
                {**methanol, 'id_process': METHANOL_SYNTHESIS, 'Y2025': 100.0},
                {**cracker, 'id_process': METHANOL_SYNTHESIS, 'Y2025': 40.0},
            ],
        )
    return path


def _investment_by_unit(config, database_path):
    rows = SectorTechnologyAttributor(config).attribute_investments(database_path, 1)
    by_unit = {}
    for row in rows:
        by_unit[row.id_production_unit] = by_unit.get(row.id_production_unit, 0.0) + row.value
    return by_unit


def test_a_cracker_investing_in_methanol_synthesis_is_not_a_methanol_investment(database_path):
    assert _investment_by_unit(AMMONIA_METHANOL_SECTOR_CONFIG, database_path) == pytest.approx({METHANOL_UNIT: 100.0})


def test_without_sector_ids_the_product_still_keeps_the_cracker_out(database_path):
    config = dataclasses.replace(AMMONIA_METHANOL_SECTOR_CONFIG, sector_ids=frozenset())
    assert _investment_by_unit(config, database_path) == pytest.approx({METHANOL_UNIT: 100.0})


def test_the_sector_filter_alone_keeps_the_cracker_out(database_path):
    attributor = SectorTechnologyAttributor(AMMONIA_METHANOL_SECTOR_CONFIG)
    units = pd.DataFrame({'id_production_unit': [METHANOL_UNIT, CRACKER_UNIT]})
    kept = attributor._keep_sector_units(units, database_path)
    assert kept['id_production_unit'].tolist() == [METHANOL_UNIT]
