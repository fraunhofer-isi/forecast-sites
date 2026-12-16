# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

import sqlite3
from contextlib import closing

import pandas as pd
import pytest

from result.sector_iamc.sector_technology_attributor import SectorTechnologyAttributor
from result.steel_iamc.steel_technology import STEEL_SECTOR_CONFIG

UNIT = 148
REGION = 9
BLAST_FURNACE = 1110
OXYGEN_FURNACE = 1210
DERIVED_GASES = 9
FLUE_GAS = 11301
BF_WIND = 11101


def _write(connection, table, rows):
    pd.DataFrame(rows).to_sql(table, connection, index=False)


@pytest.fixture
def database_path(tmp_path):
    path = tmp_path / 'output.sqlite'
    base = {'id_scenario': 1, 'id_region': REGION, 'id_production_unit': UNIT}
    with closing(sqlite3.connect(path)) as connection, connection:
        _write(connection, 'production_unit', [{'id_production_unit': UNIT, 'id_site': 1, 'id_sector': 101}])
        # The years of the export are taken from this table.
        _write(
            connection,
            'process_product_production_in_t',
            [{**base, 'id_process': OXYGEN_FURNACE, 'id_product': 121, 'Y2025': 1.0}],
        )
        _write(
            connection,
            'process_execution_count',
            [{**base, 'id_process': BLAST_FURNACE, 'Y2025': 1.0}, {**base, 'id_process': OXYGEN_FURNACE, 'Y2025': 1.0}],
        )
        _write(
            connection,
            'process_energy_carrier_production_in_gj',
            [
                {**base, 'id_process': BLAST_FURNACE, 'id_energy_carrier': DERIVED_GASES, 'Y2025': 90.0},
                {**base, 'id_process': OXYGEN_FURNACE, 'id_energy_carrier': DERIVED_GASES, 'Y2025': 10.0},
                {**base, 'id_process': BLAST_FURNACE, 'id_energy_carrier': FLUE_GAS, 'Y2025': 5.0},
            ],
        )
        _write(
            connection,
            'production_unit_energy_carrier_export_in_gj',
            [
                {**base, 'id_energy_carrier': DERIVED_GASES, 'Y2025': 50.0},
                {**base, 'id_energy_carrier': FLUE_GAS, 'Y2025': 5.0},
                {**base, 'id_energy_carrier': BF_WIND, 'Y2025': 3.0},
            ],
        )
    return path


@pytest.fixture
def sold(database_path):
    return SectorTechnologyAttributor(STEEL_SECTOR_CONFIG).attribute_sold_carriers(database_path, 1)


def test_a_sold_carrier_is_split_over_its_producers(sold):
    by_carrier = {}
    for row in sold:
        by_carrier[row.id_energy_carrier] = by_carrier.get(row.id_energy_carrier, 0.0) + row.value
    assert by_carrier == pytest.approx({DERIVED_GASES: 50.0})
    assert {row.technology.name for row in sold} == {'BF-BOF'}


def test_flue_gas_and_internal_carriers_are_not_co_products(sold):
    assert all(row.id_energy_carrier not in {FLUE_GAS, BF_WIND} for row in sold)
