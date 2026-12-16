# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

import pandas as pd
import pytest

from coupling import openprom
from coupling.openprom_prices import OpenPromCoupling, couple, price_index

GERMANY = 9
NORWAY = 29  # no OPEN-PROM region
ELECTRICITY = 1
NATURAL_GAS = 6
UCO = 240028  # no OPEN-PROM price
YEARS = [str(year) for year in range(2015, 2031)]  # like the database: from 2015


def _price_rows(sector, carrier, values):
    return {
        'Model': 'OPEN-PROM',
        'Scenario': 'test',
        'Region': 'DEU',
        'Variable': f'Price|Final Energy|Industry|{sector}|{carrier}',
        'Unit': 'k$2015/toe',
        2025: values[0],
        2030: values[1],
    }


@pytest.fixture
def config(tmp_path):
    openprom._load_sheet.cache_clear()
    results = tmp_path / 'openprom.xlsx'
    prices = pd.DataFrame(
        [
            _price_rows('Chemicals', 'Electricity', [1.0, 2.0]),  # +100 %
            _price_rows('Iron and Steel', 'Electricity', [1.0, 1.0]),  # +0 %
            _price_rows('Chemicals', 'Natural Gas', [2.0, 1.0]),  # -50 %
        ]
    )
    biomass = pd.DataFrame(columns=['Model', 'Scenario', 'Region', 'Variable', 'Unit', 2025, 2030])
    with pd.ExcelWriter(results) as writer:
        prices.to_excel(writer, sheet_name=openprom.PRICES_SHEET, index=False)
        biomass.to_excel(writer, sheet_name=openprom.FINAL_ENERGY_BIOMASS_SHEET, index=False)

    dataset = tmp_path / 'input'
    dataset.mkdir()
    pd.DataFrame({'id': [1], 'name': ['Base scenario']}).to_csv(dataset / 'id_scenario.csv', index=False)
    rows = [(1, region, carrier) for region in (GERMANY, NORWAY) for carrier in (ELECTRICITY, NATURAL_GAS, UCO)]
    price_table = pd.DataFrame(rows, columns=['id_scenario', 'id_region', 'id_energy_carrier'])
    for year in YEARS:
        price_table[year] = 10.0
    price_table.to_csv(dataset / 'energy_carrier_purchase_price_in_euro_per_gj.csv', index=False)
    pd.DataFrame({'id_scenario': [1], 'id_region': [GERMANY], 'interest_rate': [0.05]}).to_csv(
        dataset / 'region_interest_rate.csv', index=False
    )
    return OpenPromCoupling(
        input_dir=dataset, output_dir=tmp_path / 'output', openprom_file=results, base_scenario=1, target_scenario=2
    )


def _price(output, region, carrier, year):
    prices = pd.read_csv(output / 'energy_carrier_purchase_price_in_euro_per_gj.csv')
    row = prices[(prices['id_scenario'] == 2) & (prices['id_region'] == region) & (prices['id_energy_carrier'] == carrier)]
    return float(row[year].iloc[0])


def test_the_index_is_one_up_to_the_reference_year_and_interpolated_after():
    index = price_index({2025: 2.0, 2030: 3.0}, 2025, [2024, 2025, 2026, 2030, 2035])
    assert index == pytest.approx({2024: 1.0, 2025: 1.0, 2026: 1.1, 2030: 1.5, 2035: 1.5})


def test_the_price_follows_the_average_index_of_the_industry_sectors(config):
    couple(config)
    assert _price(config.output_dir, GERMANY, ELECTRICITY, '2030') == pytest.approx(15.0)  # mean of +100 % and +0 %
    assert _price(config.output_dir, GERMANY, NATURAL_GAS, '2030') == pytest.approx(5.0)
    assert _price(config.output_dir, GERMANY, ELECTRICITY, '2025') == pytest.approx(10.0)


def test_years_up_to_the_start_year_keep_the_base_price_although_the_table_starts_earlier(config):
    couple(config)
    assert _price(config.output_dir, GERMANY, ELECTRICITY, '2025') == pytest.approx(10.0)


def test_regions_and_carriers_without_open_prom_price_keep_the_base_price(config):
    couple(config)
    assert _price(config.output_dir, NORWAY, ELECTRICITY, '2030') == pytest.approx(10.0)
    assert _price(config.output_dir, GERMANY, UCO, '2030') == pytest.approx(10.0)


def test_the_new_scenario_is_a_copy_of_the_base_scenario_and_the_input_is_unchanged(config):
    couple(config)
    scenarios = pd.read_csv(config.output_dir / 'id_scenario.csv')
    assert scenarios.set_index('id')['name'].to_dict() == {1: 'Base scenario', 2: 'OPEN-PROM prices'}
    interest = pd.read_csv(config.output_dir / 'region_interest_rate.csv')
    assert sorted(interest['id_scenario']) == [1, 2]
    assert len(pd.read_csv(config.input_dir / 'region_interest_rate.csv')) == 1


def test_an_existing_output_folder_is_never_overwritten(config):
    config.output_dir.mkdir()
    with pytest.raises(FileExistsError):
        couple(config)
