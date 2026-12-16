# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

"""
Ammonia/methanol's technology taxonomy.

Unlike steel (see steel_iamc/steel_technology.py), ammonia and methanol each have only one (or
two, for methanol's fossil/renewable conversion step) product-producing process -- the route that
actually differentiates SMR vs electrolysis vs imported hydrogen sits one hop upstream, at
whichever process produced the precursor carrier (Hydrogen for ammonia, Methanol/Renewable
Methanol for methanol) consumed by that conversion step. Production and route-share are therefore
attributed via upstream_source_production_attributor.UpstreamSourceProductionAttributor, not via
SectorTechnologyAttributor.attribute_production. SectorConfig/SectorTechnologyAttributor are still
used for final energy, investments and production cost, where per-process attribution is correct
(each route's own process still buys its own fuel/incurs its own capex).

Process IDs and their roles are sourced from the ammonia/methanol runtime database and
cross-checked against this dataset's process/feedstock/output tables.
"""

from __future__ import annotations

from result.sector_iamc.sector_config import SectorConfig

# id_product
AMMONIA_PRODUCT_ID = 501
METHANOL_PRODUCT_ID = 546

AMMONIA_METHANOL_PRODUCT_IDS = {
    'ammonia': AMMONIA_PRODUCT_ID,
    'methanol': METHANOL_PRODUCT_ID,
}

COMMODITY_LABELS = {
    AMMONIA_PRODUCT_ID: 'Ammonia',
    METHANOL_PRODUCT_ID: 'Methanol',
}

# The only process that outputs the ammonia/methanol PRODUCT itself (id_product 501/546) --
# used by UpstreamSourceProductionAttributor to find each production unit's total output.
AMMONIA_PRODUCT_PROCESS_IDS = [5210]  # haber bosch
METHANOL_PRODUCT_PROCESS_IDS = [5460, 5461]  # fossil / renewable "energy carrier to product" conversion

# Route name -> process id(s) that produce the precursor carrier for that route. Verified against
# process_energy_carrier_output_in_gj_per_process_count.csv (what each process outputs) and
# process_energy_carrier_feedstock_demand_in_gj_per_process_count.csv (what it consumes).
AMMONIA_ROUTE_PROCESSES = {
    'SMR': [5120],
    'SMR + CCS': [5130],  # smr pre css
    'Biomass gasification': [5140],
    'Biomass gasification + CCS': [5150],
    'Hydrogen-derived': [5110, 5160],  # pem electrolysis, alkaline water electrolyser
    'ATR-derived': [5710],
}
# Hydrogen, Renewable H2 -- the precursor carriers haber bosch actually consumes.
AMMONIA_PRECURSOR_CARRIER_IDS = [26, 1026]
AMMONIA_IMPORTED_ROUTE_LABEL = 'Imported hydrogen-derived'

# Copies of the chemicals methanol processes that are mapped to the olefins sector (methanol for MtO).
METHANOL_SYNTHESIS_REFINERY = [411281, 411282]
BIOMASS_GASIFICATION_REFINERY = [411283, 411284]
WASTE_GASIFICATION_REFINERY = [411287]
IMPORTED_METHANOL_REFINERY = 411285
# Gasification of oil products (HFO, LFO, naphtha, gasoline, HVR) to methanol, plain and with hydrogen co-production,
# fossil and renewable feed. One route: the feed (fossil or renewable) shows in the final energy tables.
OIL_GASIFICATION = [
    *[411367, 411368, 411369, 411370, 411371, 1556043, 1556045, 1556047, 1556049, 1556051],  # fossil feed
    *[411372, 411373, 411374, 411375, 411376, 1556044, 1556046, 1556048, 1556050, 1556052],  # renewable feed
]

METHANOL_ROUTE_PROCESSES = {
    'SMR-derived': [5440],  # Methanol SMR: Natural Gas -> Methanol directly
    'Hydrogen-derived': [5410, 5411, 5412, *METHANOL_SYNTHESIS_REFINERY],  # (Sustainable) methanol synthesis
    'Biomass gasification-derived': [5421, 5422, *BIOMASS_GASIFICATION_REFINERY],  # Biomass solid -> renewable methanol
    'Waste gasification-derived': [5510, *WASTE_GASIFICATION_REFINERY],  # Waste non-RES -> methanol
    'Oil gasification-derived': OIL_GASIFICATION,
}
# Methanol, Renewable Methanol -- the precursor carriers the conversion processes consume.
METHANOL_PRECURSOR_CARRIER_IDS = [54, 1054]
METHANOL_IMPORTED_ROUTE_LABEL = 'Imported methanol'

# Processes 5170 ("Renewable H2") and 5430 ("Renewable Methanol") are lossless 1:1 import/
# conversion nodes (purchased Renewable H2/Renewable Methanol -> generic Hydrogen/Methanol) with
# no other on-site consumer of their input carrier in this dataset -- deliberately NOT listed as
# route sources above, since their output is already fully reflected in the raw purchased amount
# the "imported" route picks up; counting them separately would double-count that supply.

# -- SectorConfig, for final energy / investments / production cost (per-process attribution is
# correct there: each route's own process still buys its own fuel and incurs its own capex). --
PROCESS_TO_TECHNOLOGY = {
    5210: 'Haber-Bosch',
    5120: 'SMR',
    5130: 'SMR + CCS',
    5140: 'Biomass gasification',
    5150: 'Biomass gasification + CCS',
    5110: 'Hydrogen-derived (ammonia)',
    5160: 'Hydrogen-derived (ammonia)',
    5710: 'ATR-derived',
    5170: AMMONIA_IMPORTED_ROUTE_LABEL,
    5460: 'Conventional Methanol Synthesis',
    5461: 'Renewable Methanol Synthesis',
    5440: 'SMR-derived',
    5410: 'Hydrogen-derived (methanol)',
    5411: 'Hydrogen-derived (methanol)',
    5412: 'Hydrogen-derived (methanol)',
    5421: 'Biomass gasification-derived',
    5422: 'Biomass gasification-derived',
    5510: 'Waste gasification-derived',
    5430: METHANOL_IMPORTED_ROUTE_LABEL,
    **dict.fromkeys(METHANOL_SYNTHESIS_REFINERY, 'Hydrogen-derived (methanol)'),
    **dict.fromkeys(BIOMASS_GASIFICATION_REFINERY, 'Biomass gasification-derived'),
    **dict.fromkeys(WASTE_GASIFICATION_REFINERY, 'Waste gasification-derived'),
    IMPORTED_METHANOL_REFINERY: METHANOL_IMPORTED_ROUTE_LABEL,
    **dict.fromkeys(OIL_GASIFICATION, 'Oil gasification-derived'),
}

TECHNOLOGY_TO_PRODUCT_KEY = {
    'Haber-Bosch': 'ammonia',
    'SMR': 'ammonia',
    'SMR + CCS': 'ammonia',
    'Biomass gasification': 'ammonia',
    'Biomass gasification + CCS': 'ammonia',
    'Hydrogen-derived (ammonia)': 'ammonia',
    'ATR-derived': 'ammonia',
    AMMONIA_IMPORTED_ROUTE_LABEL: 'ammonia',
    'Conventional Methanol Synthesis': 'methanol',
    'Renewable Methanol Synthesis': 'methanol',
    'SMR-derived': 'methanol',
    'Hydrogen-derived (methanol)': 'methanol',
    'Biomass gasification-derived': 'methanol',
    'Waste gasification-derived': 'methanol',
    'Oil gasification-derived': 'methanol',
    METHANOL_IMPORTED_ROUTE_LABEL: 'methanol',
}

# Internal names disambiguate ammonia's vs methanol's "Hydrogen-derived" (same production.py route
# label, but a distinct technology_to_product_key entry is required) -- displayed identically.
TECHNOLOGY_LABELS = {
    'Hydrogen-derived (ammonia)': 'Hydrogen-derived',
    'Hydrogen-derived (methanol)': 'Hydrogen-derived',
}

AMMONIA_METHANOL_SECTOR_CONFIG = SectorConfig(
    sector_name='ammonia_methanol',
    product_ids=AMMONIA_METHANOL_PRODUCT_IDS,
    commodity_labels=COMMODITY_LABELS,
    process_to_technology=PROCESS_TO_TECHNOLOGY,
    technology_to_product_key=TECHNOLOGY_TO_PRODUCT_KEY,
    technology_labels=TECHNOLOGY_LABELS,
    # id_by_product: CO2 (high purity), CO2 (low purity), CO2 captured -- negative sell gain = CO2 transport and storage cost.
    co2_transport_storage_by_product_ids=frozenset({1, 2, 9}),
    sector_ids=frozenset({502, 503}),
    # No CCS add-on pattern (ccs_process_ids left empty): SMR+CCS/Biomass gasification+CCS are
    # each their own explicit route/process, not a generic retrofit layered onto a base route.
)
