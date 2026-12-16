# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

"""
Lime's SectorConfig for the generic sector_iamc export framework.

Routes are the kiln types. The fuel of a kiln is supplied by separate heat modules (e.g. 26115
"Natural gas proxy lime shaft heat"); they are not routes of their own, their purchased fuel is
traced to the kiln and shows in the final energy table. CCS (2001) is an add-on to any kiln.
"""

from __future__ import annotations

from result.sector_iamc.sector_config import SectorConfig

QUICKLIME_PRODUCT_ID = 260

LIME_PRODUCT_IDS = {'quicklime': QUICKLIME_PRODUCT_ID}

COMMODITY_LABELS = {QUICKLIME_PRODUCT_ID: 'Quicklime'}

PROCESS_TO_TECHNOLOGY = {
    2610: 'Shaft kiln',
    2620: 'PFRK',  # parallel flow regenerative kiln
    2621: 'Oxyfuel PFRK',
    2630: 'Rotary kiln',
    2640: 'Leilac',  # flex
    2641: 'Leilac',  # electric
}

TECHNOLOGY_TO_PRODUCT_KEY = dict.fromkeys(set(PROCESS_TO_TECHNOLOGY.values()), 'quicklime')

CCS_PROCESS_IDS = frozenset({2001})

CCS_VARIANT_OF = {technology: f'{technology}-CCS' for technology in TECHNOLOGY_TO_PRODUCT_KEY}

# Kiln heat carriers: produced by the heat modules and consumed by the kilns, never purchased.
INTERNAL_CARRIER_IDS = frozenset({26100, 26200, 26300, 26310, 26320, 26400})

# id_by_product: CO2 (high purity), CO2 (low purity), CO2 captured -- negative sell gain = CO2 transport and storage cost.
CO2_BY_PRODUCT_IDS = frozenset({1, 2, 9})

LIME_SECTOR_CONFIG = SectorConfig(
    sector_name='lime',
    product_ids=LIME_PRODUCT_IDS,
    commodity_labels=COMMODITY_LABELS,
    process_to_technology=PROCESS_TO_TECHNOLOGY,
    technology_to_product_key=TECHNOLOGY_TO_PRODUCT_KEY,
    ccs_process_ids=CCS_PROCESS_IDS,
    ccs_variant_of=CCS_VARIANT_OF,
    internal_carrier_ids=INTERNAL_CARRIER_IDS,
    co2_transport_storage_by_product_ids=CO2_BY_PRODUCT_IDS,
    sector_ids=frozenset({402}),
)
