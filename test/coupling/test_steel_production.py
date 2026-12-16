# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

import pandas as pd
import pytest

from coupling.mfa import MANDATE_COLUMNS, PRIMARY_STEEL, SECONDARY_STEEL
from coupling.steel_production import SteelCoupling, couple_eumfa, couple_remind

YEARS = {'start': 2025, 'interim': 2040, 'end': 2050}
GERMAN_BOF, GERMAN_EAF, FRENCH_EAF, NORWEGIAN_EAF = 1, 2, 3, 4
BOF_PROCESS, EAF_PROCESS = 1210, 1222


@pytest.fixture
def dataset(tmp_path):
    folder = tmp_path / 'input'
    folder.mkdir()
    tables = {
        'id_region': pd.DataFrame({'id': [9, 8, 29], 'name': ['Germany', 'France', 'Norway']}),
        'site': pd.DataFrame({'id_site': [1, 2, 3, 4], 'id_region': [9, 9, 8, 29], 'id_company': [1, 1, 1, 1]}),
        'production_unit': pd.DataFrame({'id_production_unit': [1, 2, 3, 4], 'id_site': [1, 2, 3, 4], 'id_sector': [101] * 4}),
        'sub_production_unit': pd.DataFrame(
            {
                'id_sub_production_unit': [1, 2, 3, 4],
                'id_production_unit': [1, 2, 3, 4],
                'id_process': [BOF_PROCESS, EAF_PROCESS, EAF_PROCESS, EAF_PROCESS],
                'max_process_execution_count': [10.0, 3.0, 1.0, 1.0],
            }
        ),
        'process_product_output_in_t_per_process_count': pd.DataFrame(
            {'id_process': [BOF_PROCESS, EAF_PROCESS], 'id_product': [PRIMARY_STEEL, SECONDARY_STEEL], 'output': [1.0, 1.0]}
        ),
        'production_unit_product_mapping_in_t': pd.DataFrame(
            {
                'id_product': [PRIMARY_STEEL, SECONDARY_STEEL, SECONDARY_STEEL, SECONDARY_STEEL],
                'id_production_unit': [GERMAN_BOF, GERMAN_EAF, FRENCH_EAF, NORWEGIAN_EAF],
                MANDATE_COLUMNS['start']: [60.0, 30.0, 10.0, 5.0],
                MANDATE_COLUMNS['interim']: [60.0, 30.0, 10.0, 5.0],
                MANDATE_COLUMNS['end']: [60.0, 30.0, 10.0, 5.0],
            }
        ),
    }
    for name, df in tables.items():
        df.to_csv(folder / f'{name}.csv', index=False)
    return folder


def _mandates(output):
    mapping = pd.read_csv(output / 'production_unit_product_mapping_in_t.csv').set_index('id_production_unit')
    return {period: mapping[column].to_dict() for period, column in MANDATE_COLUMNS.items()}


def test_eumfa_applies_the_growth_to_the_start_year_mandates(tmp_path, dataset):
    results = tmp_path / 'eumfa'
    results.mkdir()
    # all steel +20 % and scrap +50 % until 2040 (kt); the sum over sectors and products counts
    pd.DataFrame(
        {'region': 'EU27+1', 'time': [2025, 2025, 2040, 2050], 'sector': ['a', 'b', 'a', 'a'], 'intermediate': 'x',
         'product': 'y', 'element': 'All', 'value': [50.0, 50.0, 120.0, 100.0]}
    ).to_csv(results / 'sysenv__steel_product_market.csv', index=False)  # fmt: skip
    pd.DataFrame(
        {'region': 'EU27+1', 'time': [2025, 2040, 2050], 'intermediate': 'x', 'product': 'y', 'element': 'All',
         'value': [10.0, 15.0, 10.0]}
    ).to_csv(results / 'waste_management__available_scrap_sysenv.csv', index=False)  # fmt: skip
    config = SteelCoupling(input_dir=dataset, output_dir=tmp_path / 'output', results_dir=results, years=YEARS)

    couple_eumfa(config)

    mandates = _mandates(config.output_dir)
    # EU27+UK baseline: primary 60, secondary 40; 2040: secondary 40 x 1.5 = 60, all 100 x 1.2 = 120, primary 60
    assert mandates['interim'][GERMAN_EAF] == pytest.approx(45.0)  # keeps its share 30/40 of secondary
    assert mandates['interim'][FRENCH_EAF] == pytest.approx(15.0)
    assert mandates['interim'][GERMAN_BOF] == pytest.approx(60.0)
    assert mandates['start'][GERMAN_EAF] == pytest.approx(30.0)
    assert mandates['interim'][NORWEGIAN_EAF] == pytest.approx(5.0)  # outside EU27+UK, unchanged


def test_remind_distributes_the_eur_production_by_capacity(tmp_path, dataset):
    results = tmp_path / 'remind'
    results.mkdir()
    for flow, value in (('eaf_production__forming', 70.0), ('bof_production__forming', 40.0)):  # read swapped
        pd.DataFrame({'Time': [2025, 2040, 2050], 'Region': 'EUR', 'value': value}).to_csv(results / f'{flow}.csv', index=False)
    config = SteelCoupling(input_dir=dataset, output_dir=tmp_path / 'output', results_dir=results, years=YEARS)

    couple_remind(config)

    mandates = _mandates(config.output_dir)
    assert mandates['start'][GERMAN_BOF] == pytest.approx(70.0)
    assert mandates['start'][GERMAN_EAF] == pytest.approx(30.0)  # capacity 3 of 4 in EU27+UK
    assert mandates['start'][FRENCH_EAF] == pytest.approx(10.0)
    assert mandates['end'][NORWEGIAN_EAF] == pytest.approx(5.0)


def test_the_placeholders_have_the_columns_the_scripts_read():
    from pathlib import Path

    results = Path(__file__).parents[2] / 'resources' / 'model_results'
    assert list(pd.read_csv(results / 'REMIND_MFA' / 'eaf_production__forming.csv').columns) == ['Time', 'Region', 'value']
    eumfa = pd.read_csv(results / 'EUMFA' / 'sysenv__steel_product_market.csv')
    assert {'region', 'time', 'element', 'value'} <= set(eumfa.columns)
    openprom = pd.read_excel(results / 'OPENPROM' / 'Prices&FinalEnergyBiomass.xlsx', sheet_name=None)
    assert {'Prices', 'FinalEnergyBiomass'} <= set(openprom)
    assert {'Region', 'Variable', 2025} <= set(openprom['Prices'].columns)
