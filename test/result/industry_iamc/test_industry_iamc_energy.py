# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

"""Routes, products and the fuel of sold co-products in the energy variables of the IAMC export."""

import sqlite3
from contextlib import closing

import pandas as pd
import pytest

from result.glass_iamc.glass_technology import GLASS_SECTOR_CONFIG
from result.industry_iamc import industry_iamc_energy as energy
from result.olefins_iamc.olefins_technology import OLEFINS_SECTOR_CONFIG
from result.sector_iamc.sector_config import Technology
from result.sector_iamc.sector_technology_attributor import ResultAttribution

UNIT = 7910008
REGION = 9
NAPHTHA = 240017
HYDROGEN = 26


def test_a_glass_route_is_the_furnace_type_summed_over_the_glass_products():
    assert energy.route_label(GLASS_SECTOR_CONFIG, 'Regenerative container glass') == 'Regenerative'
    assert energy.route_label(GLASS_SECTOR_CONFIG, 'Regenerative flat glass-CCS') == 'Regenerative-CCS'


def test_every_route_of_a_configuration_has_a_product_and_a_name():
    routes = energy.routes_of(OLEFINS_SECTOR_CONFIG)
    assert ('High-Value Chemicals', 'Naphtha steam cracker') in routes
    assert ('High-Value Chemicals', 'Naphtha steam cracker-CCS') in routes


def test_all_variables_have_all_three_levels_for_energy_and_non_energy_use():
    variables = energy.energy_variables([GLASS_SECTOR_CONFIG])
    assert 'Final Energy|Industry|Non Metallic Minerals|Natural Gas' in variables
    assert 'Final Energy|Industry|Non Metallic Minerals|Glass|Natural Gas' in variables
    assert 'Final Energy|Non-Energy Use|Non Metallic Minerals|Glass|Hybrid|Electricity' in variables


@pytest.fixture
def database_path(tmp_path):
    """One cracker unit buying 100 GJ of naphtha (feedstock); the routes take 80 GJ, 20 GJ fuel the sold hydrogen."""
    path = tmp_path / 'output.sqlite'
    base = {'id_scenario': 1, 'id_region': REGION, 'id_production_unit': UNIT}
    with closing(sqlite3.connect(path)) as connection, connection:
        pd.DataFrame([{**base, 'id_process': 1, 'id_product': 611, 'Y2025': 1.0}]).to_sql(
            'process_product_production_in_t', connection, index=False
        )
        pd.DataFrame([{'id_production_unit': UNIT, 'id_site': 1, 'id_sector': 501}]).to_sql(
            'production_unit', connection, index=False
        )
        pd.DataFrame([{**base, 'id_energy_carrier': NAPHTHA, 'Y2025': 100.0}]).to_sql(
            'production_unit_energy_carrier_purchased_amount_in_gj', connection, index=False
        )
    return path


def _attribution(carrier, value, *, non_energy):
    technology = Technology(name='Naphtha steam cracker', product_id=611, has_ccs=False)
    return ResultAttribution(UNIT, REGION, 2025, technology, carrier, value, non_energy)


def test_the_fuel_behind_sold_co_products_is_a_route_so_that_the_levels_add_up(database_path):
    labelled = energy._label_attributions(OLEFINS_SECTOR_CONFIG, [_attribution(NAPHTHA, 80.0, non_energy=True)])
    residual = energy._co_product_purchases(OLEFINS_SECTOR_CONFIG, labelled, database_path, 1)
    assert residual['route'].tolist() == ['Fuel of sold co-products', 'Fuel of sold co-products'][: len(residual)]
    assert residual['gj'].sum() == pytest.approx(20.0)
    # it is labelled like the purchase it belongs to: feedstock
    assert residual.loc[residual['non_energy'], 'gj'].sum() == pytest.approx(20.0)
    assert set(residual['fuel']) == {'Crude Oil and Feedstocks'}
    assert set(residual['product']) == {'High-Value Chemicals'}
