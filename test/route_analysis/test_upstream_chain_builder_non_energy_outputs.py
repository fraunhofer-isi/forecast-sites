# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

"""A non-energy carrier output (flue gas for CCS) takes no share of a process's inputs."""

import pandas as pd
import pytest

from route_analysis.upstream_chain_builder import UpstreamChainBuilder

STOVE = 1111
BLAST_FURNACE = 1110
BF_WIND = 11101
FLUE_GAS = 11301
HARD_COAL = 3
PIG_IRON = 111


def _context():
    return {
        'process_product_production_in_t': pd.DataFrame(
            {'id_process': [BLAST_FURNACE], 'id_product': [PIG_IRON], 'Y2025': [1.0]}
        ),
        'process_energy_carrier_production_in_gj': pd.DataFrame(
            {'id_process': [STOVE, STOVE], 'id_energy_carrier': [BF_WIND, FLUE_GAS], 'Y2025': [90.0, 10.0]}
        ),
        'process_energy_carrier_energy_demand_in_gj': pd.DataFrame(
            {'id_process': [BLAST_FURNACE, STOVE], 'id_energy_carrier': [BF_WIND, HARD_COAL], 'Y2025': [90.0, 50.0]}
        ),
        'production_unit_energy_carrier_purchased_amount_in_gj': pd.DataFrame(
            {'id_energy_carrier': [HARD_COAL], 'Y2025': [50.0]}
        ),
    }


def _purchased_coal(builder):
    chain = builder.trace_upstream(PIG_IRON)
    return sum(amount for carrier, _, amount in chain.purchased_carrier_flows if carrier == HARD_COAL)


def test_flue_gas_takes_a_share_of_the_fuel_by_default():
    builder = UpstreamChainBuilder(_context(), 2025, {})
    assert _purchased_coal(builder) == pytest.approx(45.0)


def test_a_non_energy_output_takes_no_share_of_the_fuel():
    builder = UpstreamChainBuilder(_context(), 2025, {}, frozenset({FLUE_GAS}))
    assert _purchased_coal(builder) == pytest.approx(50.0)


def test_the_part_of_a_purchase_stemming_from_a_feedstock_demand_is_flagged():
    """A furnace uses 70 GJ coal as feedstock (reducing agent) and 30 GJ as energy; 70 of the 100 purchased are flagged."""
    context = {
        'process_product_production_in_t': pd.DataFrame(
            {'id_process': [BLAST_FURNACE], 'id_product': [PIG_IRON], 'Y2025': [1.0]}
        ),
        'process_energy_carrier_energy_demand_in_gj': pd.DataFrame(
            {'id_process': [BLAST_FURNACE], 'id_energy_carrier': [HARD_COAL], 'Y2025': [30.0]}
        ),
        'process_energy_carrier_feedstock_demand_in_gj': pd.DataFrame(
            {'id_process': [BLAST_FURNACE], 'id_energy_carrier': [HARD_COAL], 'Y2025': [70.0]}
        ),
        'production_unit_energy_carrier_purchased_amount_in_gj': pd.DataFrame(
            {'id_energy_carrier': [HARD_COAL], 'Y2025': [100.0]}
        ),
    }

    chain = UpstreamChainBuilder(context, 2025, {}).trace_upstream(PIG_IRON)

    assert sum(amount for *_, amount in chain.purchased_carrier_flows) == pytest.approx(100.0)
    assert sum(amount for *_, amount in chain.purchased_feedstock_flows) == pytest.approx(70.0)
