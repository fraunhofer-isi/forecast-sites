# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

import pandas as pd
import pytest

from result.industry_iamc import industry_iamc_exporter as exporter
from result.industry_iamc.industry_iamc_energy import COLUMNS, energy_values
from result.industry_iamc.industry_iamc_mapping import sector_levels

GERMANY = 9
CYPRUS = 3
REGION_NAMES = {GERMANY: 'Germany', CYPRUS: 'Cyprus'}
LIME = 402
STEEL = 101


def _values(frame):
    return {(row.variable, row.year): row.value for row in frame.itertuples()}


def _energy(rows):
    """Rows (region, sector, product, route, fuel, non_energy, gj) of 2025 as the energy table."""
    return pd.DataFrame([(*row[:6], 2025, row[6]) for row in rows], columns=COLUMNS)


class TestEnergyValues:
    @pytest.fixture
    def values(self):
        energy = _energy(
            [
                (GERMANY, 'Iron and Steel', 'Primary Steel', 'BF-BOF', 'Natural Gas', False, 3e9),
                (GERMANY, 'Iron and Steel', 'Primary Steel', 'BF-BOF-CCS', 'Natural Gas', False, 1e9),
                (GERMANY, 'Iron and Steel', 'Secondary Steel', 'Secondary EAF', 'Natural Gas', False, 2e9),
                (GERMANY, 'Iron and Steel', 'Primary Steel', 'BF-BOF', 'Hard Coal, Coke and Other Solids', True, 5e9),
            ]
        )
        return _values(energy_values(energy))

    def test_the_three_levels_of_the_template_are_reported(self, values):
        assert values[('Final Energy|Industry|Iron and Steel|Natural Gas', 2025)] == pytest.approx(6.0)
        assert values[('Final Energy|Industry|Iron and Steel|Primary Steel|Natural Gas', 2025)] == pytest.approx(4.0)
        assert values[('Final Energy|Industry|Iron and Steel|Primary Steel|BF-BOF|Natural Gas', 2025)] == pytest.approx(3.0)

    def test_feedstock_is_reported_as_non_energy_use_and_not_as_energy(self, values):
        coal = 'Hard Coal, Coke and Other Solids'
        assert values[(f'Final Energy|Non-Energy Use|Iron and Steel|Primary Steel|BF-BOF|{coal}', 2025)] == pytest.approx(5.0)
        assert (f'Final Energy|Industry|Iron and Steel|{coal}', 2025) not in values

    def test_energy_and_non_energy_use_together_are_the_purchases(self, values):
        sector_level = [v for (name, _), v in values.items() if name.count('|') == 3]
        assert sum(sector_level) == pytest.approx(11.0)


def test_sector_levels_add_the_product_only_where_a_template_sector_has_several_sectors():
    assert sector_levels(STEEL) == ['Iron and Steel']
    assert sector_levels(LIME) == ['Non Metallic Minerals', 'Non Metallic Minerals|Lime']


class TestWideTable:
    @pytest.fixture
    def wide(self):
        variable = 'Final Energy|Industry|Iron and Steel|Electricity'
        values = pd.DataFrame({'id_region': [GERMANY], 'variable': [variable], 'year': [2030], 'value': [1.5]})
        variables = [variable, 'Production|Chemicals & Petrochemicals|Ammonia']
        return exporter.wide_table(values, variables, REGION_NAMES, [2025, 2030], 'Base scenario')

    def test_every_region_and_variable_is_reported_also_with_zero(self, wide):
        assert len(wide) == 2 * 2
        cyprus = wide[wide['region'] == 'CY']
        assert cyprus[[2025, 2030]].to_numpy().sum() == 0

    def test_units_and_columns_follow_the_iamc_format(self, wide):
        assert list(wide.columns) == ['model', 'scenario', 'region', 'variable', 'unit', 2025, 2030]
        units = dict(zip(wide['variable'], wide['unit'], strict=True))
        assert units['Final Energy|Industry|Iron and Steel|Electricity'] == 'EJ/yr'
        assert units['Production|Chemicals & Petrochemicals|Ammonia'] == 'Mt/yr'

    def test_a_value_is_in_the_right_region_and_year(self, wide):
        row = wide[(wide['region'] == 'DE') & wide['variable'].str.startswith('Final Energy')]
        assert row[2030].iloc[0] == pytest.approx(1.5)
        assert row[2025].iloc[0] == 0


class TestEmissions:
    @pytest.fixture
    def rows(self):
        def unit(sector, unit_id):
            return {'id_region': [GERMANY], 'id_sector': [sector], 'id_production_unit': [unit_id]}

        def sector(sector_id):
            return {'id_region': [GERMANY], 'id_sector': [sector_id]}

        emissions = {
            'energy': pd.DataFrame({**unit(LIME, 1), 'Y2025': [3e6]}),
            'process': pd.DataFrame({**unit(LIME, 1), 'Y2025': [6e6]}),
            'captured': pd.DataFrame({**unit(LIME, 1), 'Y2025': [4.5e6]}),
            'renewably_bound': pd.DataFrame({**sector(LIME), 'Y2025': [1e6]}),
            'downstream': pd.DataFrame({**sector(LIME), 'Y2025': [2e6]}),
        }
        return _values(exporter.emission_values(emissions))

    def test_captured_co2_is_split_by_the_shares_of_energy_and_process_emissions(self, rows):
        assert rows[('Carbon Capture|Energy|Demand|Industry|Non Metallic Minerals|Lime', 2025)] == pytest.approx(1.5)
        assert rows[('Carbon Capture|Industrial Processes|Non Metallic Minerals|Lime', 2025)] == pytest.approx(3.0)

    def test_emissions_are_net_of_their_captured_part_at_sector_and_product_level(self, rows):
        assert rows[('Emissions|CO2|Energy|Demand|Industry|Non Metallic Minerals', 2025)] == pytest.approx(1.5)
        assert rows[('Emissions|CO2|Energy|Demand|Industry|Non Metallic Minerals|Lime', 2025)] == pytest.approx(1.5)
        assert rows[('Emissions|CO2|Industrial Processes|Non Metallic Minerals', 2025)] == pytest.approx(3.0)

    def test_carbon_balance_subtracts_renewably_bound_and_adds_downstream(self, rows):
        assert rows[('Emissions|CO2|Industry|Non Metallic Minerals|Lime|Carbon Balance', 2025)] == pytest.approx(5.5)


class TestProduction:
    @pytest.fixture
    def rows(self):
        production = pd.DataFrame(
            {
                'id_region': [GERMANY] * 6,
                'id_sector': [403, 403, 501, 501, 301, 301],
                'id_product': [410, 411, 611, 58001, 311, 321],  # flat and container glass, olefins, aromatics, pulp, paper
                'Y2025': [1e6, 2e6, 5e6, 1e6, 4e6, 3e6],
            }
        )
        return _values(exporter.production_values(production))

    def test_products_of_one_name_are_summed_in_mt(self, rows):
        assert rows[('Production|Non Metallic Minerals|Glass', 2025)] == pytest.approx(3.0)

    def test_high_value_chemicals_is_the_total_of_olefins_and_btx(self, rows):
        assert rows[('Production|Chemicals & Petrochemicals|High-Value Chemicals|Olefins', 2025)] == pytest.approx(5.0)
        assert rows[('Production|Chemicals & Petrochemicals|High-Value Chemicals', 2025)] == pytest.approx(6.0)

    def test_pulp_and_paper_are_reported_separately(self, rows):
        assert rows[('Production|Paper and Pulp|Pulp', 2025)] == pytest.approx(4.0)
        assert rows[('Production|Paper and Pulp|Paper', 2025)] == pytest.approx(3.0)


def test_the_notes_sheet_is_written_next_to_the_data(tmp_path):
    excel_path = tmp_path / 'industry_iamc.xlsx'
    pd.DataFrame({'variable': ['x']}).to_excel(excel_path, index=False)
    exporter._write_notes_sheet(excel_path)
    notes = pd.read_excel(excel_path, sheet_name=exporter.NOTES_SHEET)
    assert notes['note'].tolist() == exporter.NOTES
    assert any('biomass' in note for note in exporter.NOTES)
    assert any('Non-Energy Use' in note for note in exporter.NOTES)
