# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

"""Capacity processes coupled by link by-products, several products in one chain, untraced CO2 by-products."""

import pandas as pd
import pytest

from route_analysis.upstream_chain_builder import UpstreamChainBuilder

MODULE = 411377
FURNACE = 411264
SYNTHESIS = 5411
LINK = 1010
CO2 = 9
OLEFINS = 240020
AROMATICS = 240021
OLEFINS_PRODUCT = 611
AROMATICS_PRODUCT = 58001
OLEFINS_CONVERTER = 411275
AROMATICS_CONVERTER = 58600
NAPHTHA = 240017
DERIVED_GASES = 9
METHANOL = 54


def _frame(columns, rows):
    return pd.DataFrame(rows, columns=[*columns, 'Y2025'])


def _cracker_context():
    """A naphtha module makes 60 GJ olefins and 40 GJ aromatics from 100 GJ naphtha; its furnace burns 20 GJ gas."""
    return {
        'process_product_production_in_t': _frame(
            ['id_process', 'id_product'],
            [(OLEFINS_CONVERTER, OLEFINS_PRODUCT, 60.0), (AROMATICS_CONVERTER, AROMATICS_PRODUCT, 40.0)],
        ),
        'process_energy_carrier_production_in_gj': _frame(
            ['id_process', 'id_energy_carrier'], [(MODULE, OLEFINS, 60.0), (MODULE, AROMATICS, 40.0)]
        ),
        'process_energy_carrier_feedstock_demand_in_gj': _frame(
            ['id_process', 'id_energy_carrier'],
            [(MODULE, NAPHTHA, 100.0), (OLEFINS_CONVERTER, OLEFINS, 60.0), (AROMATICS_CONVERTER, AROMATICS, 40.0)],
        ),
        'process_energy_carrier_energy_demand_in_gj': _frame(
            ['id_process', 'id_energy_carrier'], [(FURNACE, DERIVED_GASES, 20.0)]
        ),
        'process_by_product_production_in_t': _frame(['id_process', 'id_by_product'], [(MODULE, LINK, 1.0)]),
        'process_by_product_feedstock_demand_in_t': _frame(['id_process', 'id_by_product'], [(FURNACE, LINK, 1.0)]),
        'production_unit_energy_carrier_purchased_amount_in_gj': _frame(
            ['id_energy_carrier'], [(NAPHTHA, 100.0), (DERIVED_GASES, 20.0)]
        ),
    }


def _purchases(chain):
    totals = {}
    for carrier, process, amount in chain.purchased_carrier_flows:
        totals[(carrier, process)] = totals.get((carrier, process), 0.0) + amount
    return totals


def test_both_products_in_one_chain_count_the_module_once():
    builder = UpstreamChainBuilder(_cracker_context(), 2025, {}, link_by_product_ids=frozenset({LINK}))
    chain = builder.trace_upstream([OLEFINS_PRODUCT, AROMATICS_PRODUCT])
    assert _purchases(chain)[(NAPHTHA, MODULE)] == pytest.approx(100.0)


def test_the_capacity_process_is_traced_with_the_share_of_its_module():
    builder = UpstreamChainBuilder(_cracker_context(), 2025, {}, link_by_product_ids=frozenset({LINK}))
    only_olefins = _purchases(builder.trace_upstream(OLEFINS_PRODUCT))
    both = _purchases(builder.trace_upstream([OLEFINS_PRODUCT, AROMATICS_PRODUCT]))
    assert only_olefins[(DERIVED_GASES, FURNACE)] == pytest.approx(12.0)  # 60 % of the furnace
    assert both[(DERIVED_GASES, FURNACE)] == pytest.approx(20.0)


def test_without_links_the_capacity_process_is_not_found():
    chain = UpstreamChainBuilder(_cracker_context(), 2025, {}).trace_upstream([OLEFINS_PRODUCT, AROMATICS_PRODUCT])
    assert (DERIVED_GASES, FURNACE) not in _purchases(chain)


def test_captured_co2_takes_no_share_of_its_producer():
    """A gasifier makes methanol and captured CO2; the CO2 is used by a methanol synthesis in the chain."""
    gasifier, methanol_product = 411367, 546
    context = {
        'process_product_production_in_t': _frame(['id_process', 'id_product'], [(5460, methanol_product, 1.0)]),
        'process_energy_carrier_production_in_gj': _frame(
            ['id_process', 'id_energy_carrier'], [(gasifier, METHANOL, 90.0), (SYNTHESIS, METHANOL, 10.0)]
        ),
        'process_energy_carrier_feedstock_demand_in_gj': _frame(
            ['id_process', 'id_energy_carrier'], [(gasifier, 8, 100.0), (5460, METHANOL, 100.0)]
        ),
        'process_by_product_production_in_t': _frame(['id_process', 'id_by_product'], [(gasifier, CO2, 50.0)]),
        'process_by_product_feedstock_demand_in_t': _frame(['id_process', 'id_by_product'], [(SYNTHESIS, CO2, 5.0)]),
        'production_unit_energy_carrier_purchased_amount_in_gj': _frame(['id_energy_carrier'], [(8, 100.0)]),
    }
    counted_twice = UpstreamChainBuilder(context, 2025, {}).trace_upstream(methanol_product)
    once = UpstreamChainBuilder(context, 2025, {}, untraced_by_product_ids=frozenset({CO2})).trace_upstream(methanol_product)
    # without: the CO2 leads back to the gasifier (its share is then limited to 100 % by the tracer)
    assert any(producer == gasifier for producer, *_ in counted_twice.by_product_flows)
    assert not once.by_product_flows
    assert _purchases(once)[(8, gasifier)] == pytest.approx(100.0)


def test_a_process_reached_by_its_link_and_by_its_output_counts_once():
    """The furnace serves its module by the link and also supplies the module's steam: still 20 GJ, not 40."""
    steam = 33
    context = _cracker_context()
    context['process_energy_carrier_production_in_gj'] = _frame(
        ['id_process', 'id_energy_carrier'], [(MODULE, OLEFINS, 60.0), (MODULE, AROMATICS, 40.0), (FURNACE, steam, 5.0)]
    )
    context['process_energy_carrier_energy_demand_in_gj'] = _frame(
        ['id_process', 'id_energy_carrier'], [(FURNACE, DERIVED_GASES, 20.0), (MODULE, steam, 5.0)]
    )
    builder = UpstreamChainBuilder(context, 2025, {}, link_by_product_ids=frozenset({LINK}))
    purchases = _purchases(builder.trace_upstream([OLEFINS_PRODUCT, AROMATICS_PRODUCT]))
    assert purchases[(DERIVED_GASES, FURNACE)] == pytest.approx(20.0)
