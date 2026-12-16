# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

"""
Steel's SectorConfig for the generic sector_iamc export framework.

See result/sector_iamc/sector_config.py. This is a worked example for building a config for any
other sector (ammonia, methanol, ...) once its process definitions are ready.
"""

from __future__ import annotations

from result.sector_iamc.sector_config import SectorConfig

# id_product
STEEL_PRODUCT_IDS = {
    'raw_steel': 121,
    'secondary_steel': 123,  # EAF-secondary output (122 is scrap, the feedstock, since the raw_steel_clean fix)
}

COMMODITY_LABELS = {
    121: 'Raw steel',
    123: 'Secondary steel',
}

# id_process -> base technology name. Processes not listed here are outside steel's technology
# taxonomy (e.g. CCS -- handled separately below -- or another sector's processes).
PROCESS_TO_TECHNOLOGY = {
    1110: 'BF-BOF',  # Blast furnace
    1111: 'BF-BOF',  # Blast furnace wind (hot-blast stove) - where the BF's coal/NG is actually burned
    1210: 'BF-BOF',  # Basic Oxygen Furnace
    1220: 'DRI-NG-EAF',  # EAF (primary - could be DRI or EAF)
    1222: 'Secondary EAF',  # Scrap-based
    1120: 'DRI-NG-EAF',  # DRI
    1121: 'DRI-H2-EAF',  # H2 switch for DRI
    1122: 'DRI-NG-EAF',  # NG switch for DRI
}

TECHNOLOGY_TO_PRODUCT_KEY = {
    'BF-BOF': 'raw_steel',
    'DRI-H2-EAF': 'raw_steel',
    'DRI-NG-EAF': 'raw_steel',
    'Secondary EAF': 'secondary_steel',
}

# CCS (processes 1-4) is a generic add-on, not BF-BOF-specific: process 4 is the BF-BOF-specific
# postcombustion variant, while 1-3 are generic CCS configurations that can pair with any base
# pathway (DRI-NG-EAF, DRI-H2-EAF, Secondary-EAF, ...).
CCS_PROCESS_IDS = frozenset({1, 2, 3, 4})

CCS_VARIANT_OF = {
    'BF-BOF': 'BF-BOF-CCS',
    'DRI-H2-EAF': 'DRI-H2-EAF-CCS',
    'DRI-NG-EAF': 'DRI-NG-EAF-CCS',
    'Secondary EAF': 'Secondary EAF-CCS',
}

# The primary EAF (1220) turns the DRI of either fuel route into raw steel, so its output cannot
# tell the routes apart. The DRI fuel-switch processes can: split the EAF's output by their
# execution counts in the same production unit/year.
SHARED_OUTPUT_SPLIT = {
    1220: {1121: 'DRI-H2-EAF', 1122: 'DRI-NG-EAF'},
}

# id_by_product: CO2 (high purity), CO2 (low purity), CO2 captured. Their (negative) sell gain is the
# CO2 transport-and-storage cost.
CO2_BY_PRODUCT_IDS = frozenset({1, 2, 9})

# Internal carrier IDs (exclude from final energy): BF wind, reducing agent.
INTERNAL_CARRIER_IDS = frozenset({11101, 11201})

STEEL_SECTOR_CONFIG = SectorConfig(
    sector_name='steel',
    product_ids=STEEL_PRODUCT_IDS,
    commodity_labels=COMMODITY_LABELS,
    process_to_technology=PROCESS_TO_TECHNOLOGY,
    technology_to_product_key=TECHNOLOGY_TO_PRODUCT_KEY,
    ccs_process_ids=CCS_PROCESS_IDS,
    ccs_variant_of=CCS_VARIANT_OF,
    internal_carrier_ids=INTERNAL_CARRIER_IDS,
    shared_output_split=SHARED_OUTPUT_SPLIT,
    co2_transport_storage_by_product_ids=CO2_BY_PRODUCT_IDS,
    sector_ids=frozenset({101}),
    # Blast furnace coal (hard coal, coke): feedstock in the process data, but final energy of steel.
    feedstock_as_energy=frozenset({(1110, 3), (1110, 4)}),
    # table_names and technology_labels omitted: steel's technology names are already their own
    # IAMC labels, and the default "{sector_name}_{logical_key}" table names already match the
    # established steel_* table names exactly.
)
