# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

import pytest

from result.lime_iamc.lime_technology import LIME_SECTOR_CONFIG
from result.sector_iamc.sector_technology_attributor import SectorTechnologyAttributor
from route_analysis.upstream_chain import UpstreamChain

SHAFT_KILN = 2610
PFRK = 2620
LIGNITE_SHAFT_HEAT = 26114
LIME_SHAFT_HEAT = 26100
LIGNITE = 5
ELECTRICITY = 1


@pytest.fixture
def attributor():
    return SectorTechnologyAttributor(LIME_SECTOR_CONFIG)


def _shared_heat_module_chain():
    """Two kilns of one unit take 30 and 10 GJ of the shaft heat of one lignite heat module."""
    chain = UpstreamChain()
    chain.process_ids = {SHAFT_KILN, PFRK, LIGNITE_SHAFT_HEAT}
    chain.carrier_flows = [
        (LIGNITE_SHAFT_HEAT, LIME_SHAFT_HEAT, SHAFT_KILN, 30.0),
        (LIGNITE_SHAFT_HEAT, LIME_SHAFT_HEAT, PFRK, 10.0),
    ]
    chain.purchased_carrier_flows = [
        (LIGNITE, LIGNITE_SHAFT_HEAT, 44.0),
        (ELECTRICITY, SHAFT_KILN, 2.0),
    ]
    return chain


class TestRouteProcessShares:
    def test_a_route_process_keeps_its_own_purchase(self, attributor):
        assert attributor._route_process_shares(SHAFT_KILN, {}) == {SHAFT_KILN: 1.0}

    def test_a_heat_module_passes_its_purchase_to_the_kilns_by_their_heat_use(self, attributor):
        consumers = attributor._consumers_by_producer(_shared_heat_module_chain())
        shares = attributor._route_process_shares(LIGNITE_SHAFT_HEAT, consumers)
        assert shares == pytest.approx({SHAFT_KILN: 0.75, PFRK: 0.25})

    def test_the_share_passes_through_several_non_route_processes(self, attributor):
        consumers = {101: {102: 5.0}, 102: {SHAFT_KILN: 1.0, PFRK: 3.0}}
        assert attributor._route_process_shares(101, consumers) == pytest.approx({SHAFT_KILN: 0.25, PFRK: 0.75})

    def test_a_purchase_that_reaches_no_route_process_is_dropped(self, attributor):
        assert attributor._route_process_shares(101, {101: {102: 1.0}}) == {}

    def test_a_cycle_of_non_route_processes_ends(self, attributor):
        consumers = {101: {102: 1.0}, 102: {101: 1.0, SHAFT_KILN: 1.0}}
        assert attributor._route_process_shares(101, consumers) == pytest.approx({SHAFT_KILN: 0.5})


class TestMergePurchasedFlows:
    def test_the_fuel_of_a_shared_heat_module_is_split_over_the_kilns(self, attributor):
        merged = attributor._merge_purchased_flows(_shared_heat_module_chain())
        assert merged == pytest.approx(
            {
                (LIGNITE, LIGNITE_SHAFT_HEAT, SHAFT_KILN): 33.0,
                (LIGNITE, LIGNITE_SHAFT_HEAT, PFRK): 11.0,
                (ELECTRICITY, SHAFT_KILN, SHAFT_KILN): 2.0,
            }
        )

    def test_the_kiln_heat_carrier_itself_is_never_counted(self, attributor):
        chain = _shared_heat_module_chain()
        chain.purchased_carrier_flows.append((LIME_SHAFT_HEAT, SHAFT_KILN, 5.0))
        merged = attributor._merge_purchased_flows(chain)
        assert all(carrier != LIME_SHAFT_HEAT for carrier, _, _ in merged)

    def test_a_purchase_reached_twice_in_a_chain_is_added(self, attributor):
        """A gasifier-like loop reaches one purchase twice: 94 via the product and 6 via its own co-output."""
        chain = UpstreamChain()
        chain.process_ids = {SHAFT_KILN}
        chain.purchased_carrier_flows = [(LIGNITE, SHAFT_KILN, 94.0), (LIGNITE, SHAFT_KILN, 6.0)]

        merged = attributor._merge_purchased_flows(chain)

        assert merged == pytest.approx({(LIGNITE, SHAFT_KILN, SHAFT_KILN): 100.0})

    def test_a_capacity_process_serves_the_module_producing_its_link(self, attributor):
        """A furnace consuming the link by-product of a kiln module gets the kiln's route."""
        furnace = 999001
        chain = UpstreamChain()
        chain.process_ids = {SHAFT_KILN, furnace}
        chain.link_flows = [(furnace, 1010, SHAFT_KILN, 1.0)]
        chain.purchased_carrier_flows = [(LIGNITE, furnace, 20.0)]

        merged = attributor._merge_purchased_flows(chain)

        assert merged == pytest.approx({(LIGNITE, furnace, SHAFT_KILN): 20.0})

    def test_a_feedstock_demand_can_count_as_energy_use_by_configuration(self):
        """The blast furnace coal is feedstock in the process data and final energy in the export."""
        from result.steel_iamc.steel_technology import STEEL_SECTOR_CONFIG

        blast_furnace, coal = 1110, 3
        chain = UpstreamChain()
        chain.process_ids = {blast_furnace}
        chain.purchased_carrier_flows = [(coal, blast_furnace, 100.0)]
        chain.purchased_feedstock_flows = [(coal, blast_furnace, 70.0)]
        steel = SectorTechnologyAttributor(STEEL_SECTOR_CONFIG)

        assert steel._merge_purchased_flows(chain, feedstock=True) == {}
        assert SectorTechnologyAttributor(LIME_SECTOR_CONFIG)._merge_purchased_flows(chain, feedstock=True) == {}
        assert steel._merge_purchased_flows(chain) == pytest.approx({(coal, blast_furnace, blast_furnace): 100.0})
