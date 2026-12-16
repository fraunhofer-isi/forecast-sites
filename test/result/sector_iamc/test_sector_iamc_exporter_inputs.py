# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

import sqlite3
from contextlib import closing

import pandas as pd
import pytest

from result.iamc_mappings import region_name_to_iamc_code, resolve_scenario_name
from result.sector_iamc import sector_iamc_exporter


@pytest.fixture
def database_path(tmp_path):
    path = tmp_path / 'output.sqlite'
    with closing(sqlite3.connect(path)) as connection, connection:
        pd.DataFrame({'id': [1], 'name': ['Base scenario']}).to_sql('id_scenario', connection, index=False)
        pd.DataFrame({'id': [9, 4], 'name': ['Germany', 'Czech_Republic']}).to_sql('id_region', connection, index=False)
    return path


class TestReadInputTables:
    def test_scenario_name_comes_from_the_id_scenario_table(self, database_path):
        scenario_table = sector_iamc_exporter.read_scenario_table(database_path)
        assert resolve_scenario_name(1, scenario_table) == 'Base scenario'

    def test_missing_scenario_table_falls_back_to_the_id(self, tmp_path):
        path = tmp_path / 'empty.sqlite'
        sqlite3.connect(path).close()
        assert sector_iamc_exporter.read_scenario_table(path) is None
        assert resolve_scenario_name(1, None) == '1'

    def test_region_names_are_read_by_id(self, database_path):
        region_names = sector_iamc_exporter._read_region_names(database_path)
        assert region_names == {9: 'Germany', 4: 'Czech_Republic'}


class TestRegionCodes:
    @pytest.mark.parametrize(
        ('region_name', 'code'),
        [
            ('Cyprus', 'CY'),
            ('Malta', 'MT'),
            ('Turkey', 'TR'),
            ('Serbia', 'RS'),
            ('Iceland', 'IS'),
            ('Liechtenstein', 'LI'),
            ('Czech_Republic', 'CZ'),
        ],
    )
    def test_every_region_of_the_transience_database_has_a_code(self, region_name, code):
        assert region_name_to_iamc_code(region_name) == code
