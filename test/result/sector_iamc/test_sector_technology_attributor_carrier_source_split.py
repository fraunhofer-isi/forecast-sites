# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

"""The route of a pool converter follows the suppliers of its pool, recursively (olefins <- MtO <- methanol)."""

import pytest

from result.olefins_iamc.olefins_technology import (
    METHANOL,
    OLEFINS,
    OLEFINS_SECTOR_CONFIG,
    RENEWABLE_METHANOL,
)
from result.sector_iamc.sector_technology_attributor import SectorTechnologyAttributor

UNIT = (1, 9, 2035)
OLEFINS_PRODUCT = 411275
NAPHTHA_CRACKER = 411377
MTO = 411262
METHANOL_FROM_HYDROGEN = 5411
UNKNOWN_SUPPLIER = 999999


@pytest.fixture
def attributor():
    return SectorTechnologyAttributor(OLEFINS_SECTOR_CONFIG)


def _shares(attributor, supply, process=OLEFINS_PRODUCT):
    return attributor._carrier_source_shares(process, UNIT, supply, frozenset({process}))


def test_the_olefins_product_follows_the_suppliers_of_the_olefins_pool(attributor):
    supply = {(*UNIT, OLEFINS): {('process', NAPHTHA_CRACKER): 90.0, ('purchase', OLEFINS): 10.0}}
    assert _shares(attributor, supply) == pytest.approx({'Naphtha steam cracker': 0.9, 'Imported': 0.1})


def test_mto_passes_on_the_sources_of_its_methanol(attributor):
    supply = {
        (*UNIT, OLEFINS): {('process', NAPHTHA_CRACKER): 50.0, ('process', MTO): 50.0},
        (*UNIT, METHANOL): {('process', METHANOL_FROM_HYDROGEN): 30.0, ('purchase', METHANOL): 10.0},
        (*UNIT, RENEWABLE_METHANOL): {('purchase', RENEWABLE_METHANOL): 10.0},
    }
    assert _shares(attributor, supply) == pytest.approx(
        {'Naphtha steam cracker': 0.5, 'MtO/MtA - Hydrogen': 0.3, 'MtO/MtA - Fossil': 0.1, 'MtO/MtA - Imported': 0.1}
    )


def test_a_supplier_without_route_counts_for_the_fallback(attributor):
    supply = {(*UNIT, OLEFINS): {('process', UNKNOWN_SUPPLIER): 1.0}}
    assert _shares(attributor, supply) == {'Other': 1.0}


def test_mto_without_methanol_supply_keeps_its_fallback(attributor):
    supply = {(*UNIT, OLEFINS): {('process', MTO): 1.0}}
    assert _shares(attributor, supply) == {'MtO/MtA - Other': 1.0}


def test_no_supply_means_no_split(attributor):
    assert _shares(attributor, {}) == {}
