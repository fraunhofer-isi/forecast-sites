# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

"""
Cement's SectorConfig for the generic sector_iamc export framework.

All cement plants of the Transience database run the same chain: cyclone calciner (2220), dry rotary
kiln (2310) and cement mill (2500). The fuel comes from heat modules and shows in the final energy
table, so there is one route, with a CCS variant (2001).
"""

from __future__ import annotations

from result.sector_iamc.sector_config import SectorConfig

CEMENT_PRODUCT_ID = 250

DRY_KILN = 'Dry kiln'

CEMENT_SECTOR_CONFIG = SectorConfig(
    sector_name='cement',
    product_ids={'cement': CEMENT_PRODUCT_ID},
    commodity_labels={CEMENT_PRODUCT_ID: 'Cement'},
    process_to_technology={2220: DRY_KILN, 2310: DRY_KILN, 2500: DRY_KILN},
    technology_to_product_key={DRY_KILN: 'cement'},
    ccs_process_ids=frozenset({2001}),
    ccs_variant_of={DRY_KILN: f'{DRY_KILN}-CCS'},
    # id_by_product: CO2 (high purity), CO2 (low purity), CO2 captured -- negative sell gain = CO2 transport and storage cost.
    co2_transport_storage_by_product_ids=frozenset({1, 2, 9}),
    sector_ids=frozenset({401}),
)
