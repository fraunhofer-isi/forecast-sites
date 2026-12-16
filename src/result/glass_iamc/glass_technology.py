# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

"""
Glass's SectorConfig for the generic sector_iamc export framework.

Routes are the furnace types. A furnace makes one glass product, so each route is named by furnace
type and product (e.g. "Regenerative container glass"). The fuel comes from heat modules and shows in
the final energy table. "Pulp paper CCS" (3040) is used as a conservative proxy for glass CCS.
"""

from __future__ import annotations

from result.sector_iamc.sector_config import SectorConfig

FLAT_GLASS = 410
CONTAINER_GLASS = 411
SPECIAL_GLASS = 412

GLASS_PRODUCT_IDS = {'flat': FLAT_GLASS, 'container': CONTAINER_GLASS, 'special': SPECIAL_GLASS}

COMMODITY_LABELS = {FLAT_GLASS: 'Flat glass', CONTAINER_GLASS: 'Container glass', SPECIAL_GLASS: 'Special and other glass'}

# id_process -> (furnace type, product key)
FURNACES = {
    4110: ('Regenerative', 'flat'),
    4120: ('Regenerative', 'container'),
    4130: ('Regenerative', 'special'),
    4210: ('Hybrid', 'flat'),
    4220: ('Hybrid', 'container'),
    4230: ('Hybrid', 'special'),
    4310: ('Electric', 'flat'),
    4320: ('Electric', 'container'),
    4330: ('Electric', 'special'),
    4420: ('Recuperative', 'container'),
    4510: ('Oxyfuel', 'flat'),
    4520: ('Oxyfuel', 'container'),
    4530: ('Oxyfuel', 'special'),
}

PRODUCT_NAMES = {'flat': 'flat glass', 'container': 'container glass', 'special': 'special and other glass'}

PROCESS_TO_TECHNOLOGY = {process: f'{furnace} {PRODUCT_NAMES[product]}' for process, (furnace, product) in FURNACES.items()}

TECHNOLOGY_TO_PRODUCT_KEY = {f'{furnace} {PRODUCT_NAMES[product]}': product for furnace, product in FURNACES.values()}

GLASS_SECTOR_CONFIG = SectorConfig(
    sector_name='glass',
    product_ids=GLASS_PRODUCT_IDS,
    commodity_labels=COMMODITY_LABELS,
    process_to_technology=PROCESS_TO_TECHNOLOGY,
    technology_to_product_key=TECHNOLOGY_TO_PRODUCT_KEY,
    ccs_process_ids=frozenset({3040}),
    ccs_variant_of={technology: f'{technology}-CCS' for technology in TECHNOLOGY_TO_PRODUCT_KEY},
    # id_by_product: CO2 (high purity), CO2 (low purity), CO2 captured -- negative sell gain = CO2 transport and storage cost.
    co2_transport_storage_by_product_ids=frozenset({1, 2, 9}),
    sector_ids=frozenset({403}),
)
