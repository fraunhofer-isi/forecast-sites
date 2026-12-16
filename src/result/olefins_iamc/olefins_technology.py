# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

"""
Olefins and aromatics' SectorConfig for the generic sector_iamc export framework.

The products are made from carrier pools (olefins, aromatics and their renewable variants), which
are fed by crackers, MtO/MtA and other routes. The product converters are therefore split by the
suppliers of their pool (CarrierSourceSplit); MtO/MtA in turn by the source of its methanol.
Fossil and renewable feed of a route are one route: the feed shows in the final energy table.
"""

from __future__ import annotations

from result.sector_iamc.sector_config import CarrierSourceSplit, SectorConfig

OLEFINS_PRODUCT_ID = 611
AROMATICS_PRODUCT_ID = 58001

OLEFINS = 240020
AROMATICS = 240021
RENEWABLE_OLEFINS = 240042
RENEWABLE_AROMATICS = 240043
METHANOL = 54
RENEWABLE_METHANOL = 1054

IMPORTED = 'Imported'
OTHER = 'Other'

ROUTES = {
    'Naphtha steam cracker': [411377, 411380, 411381, 411382, 411388, 411383, 411384, 411386, 411387, 411389],
    'Gas steam cracker': [53217, 1556018, 1556019, 1556020],
    'Electric steam cracker': [*range(1556006, 1556017), 1556021, 1556022, 1556023],
    'Refinery cracking': [411217, 411218, 411318, 411319, 411440, 411441],  # catalytic cracking, FCC, CRF
    'Other bio-based': [411289, 411293, 411431],  # organosolv lignin, lignin to BTX, HVO
    'Chemical recycling': [411295],  # catalysed plastic waste pyrolysis
}

RENEWABLE_OIL_GASIFICATION = [411372, 411373, 411374, 411375, 411376, 1556044, 1556046, 1556048, 1556050, 1556052]

# Methanol producers -> source of the methanol of MtO/MtA. Bought methanol is fossil, bought
# renewable methanol imported (see MTO_MTA_SPLIT).
METHANOL_SOURCES = {
    'MtO/MtA - Hydrogen': [5411, 5412, 411281, 411282],
    # Biomass: biomass gasification and gasification of renewable (bio-based) oil products
    'MtO/MtA - Biomass': [5421, 5422, 411283, 411284, *RENEWABLE_OIL_GASIFICATION],
    'MtO/MtA - Waste': [5510, 411287],
    'MtO/MtA - Fossil': [5440, 411367, 411368, 411369, 411370, 411371, 1556043, 1556045, 1556047, 1556049, 1556051],
    'MtO/MtA - Imported': [5430, 411285],
}
MTO_MTA_OTHER = 'MtO/MtA - Other'

MTO_MTA = [411262, 411263, 411269, 411270]  # MtO fossil/renewable, MtA fossil/renewable

MTO_MTA_SPLIT = CarrierSourceSplit(
    carrier_ids=frozenset({METHANOL, RENEWABLE_METHANOL}),
    purchased_technology={METHANOL: 'MtO/MtA - Fossil', RENEWABLE_METHANOL: 'MtO/MtA - Imported'},
)

# Product converters and pool-to-pool conversions -> the pool whose suppliers decide the route.
POOL_CONVERTERS = {
    411275: OLEFINS,  # Olefins product
    411277: RENEWABLE_OLEFINS,  # Renewable olefins product
    411278: RENEWABLE_OLEFINS,  # Renewable olefins product renewable
    # Renewable olefins product (relabeling): consumes the product of 411278, which is made from the
    # renewable olefins pool, so the pool's suppliers decide its route as well.
    411279: RENEWABLE_OLEFINS,
    58600: AROMATICS,  # Aromatics product
    411276: RENEWABLE_OLEFINS,  # Renewable olefins -> olefins pool
    411296: RENEWABLE_AROMATICS,  # Renewable aromatics -> aromatics pool
}

PURCHASED_POOLS = {OLEFINS: IMPORTED, AROMATICS: IMPORTED, RENEWABLE_OLEFINS: IMPORTED, RENEWABLE_AROMATICS: IMPORTED}

PROCESS_TO_TECHNOLOGY = {
    **{process: route for route, processes in ROUTES.items() for process in processes},
    **{process: source for source, processes in METHANOL_SOURCES.items() for process in processes},
    **dict.fromkeys(MTO_MTA, MTO_MTA_OTHER),  # fallback where no methanol source is found
    **dict.fromkeys(POOL_CONVERTERS, OTHER),  # fallback where no supplier is found
}

CARRIER_SOURCE_SPLIT = {
    **dict.fromkeys(MTO_MTA, MTO_MTA_SPLIT),
    **{
        process: CarrierSourceSplit(carrier_ids=frozenset({pool}), purchased_technology=PURCHASED_POOLS)
        for process, pool in POOL_CONVERTERS.items()
    },
}

TECHNOLOGIES = {*PROCESS_TO_TECHNOLOGY.values(), IMPORTED}

OLEFINS_SECTOR_CONFIG = SectorConfig(
    sector_name='olefins',
    product_ids={'olefins': OLEFINS_PRODUCT_ID, 'aromatics': AROMATICS_PRODUCT_ID},
    commodity_labels={OLEFINS_PRODUCT_ID: 'Olefins', AROMATICS_PRODUCT_ID: 'Aromatics'},
    process_to_technology=PROCESS_TO_TECHNOLOGY,
    # A route makes olefins and aromatics; production is booked to the product actually made.
    technology_to_product_key=dict.fromkeys(TECHNOLOGIES, 'olefins'),
    ccs_process_ids=frozenset({411309}),  # Refinery CC
    ccs_variant_of={technology: f'{technology}-CCS' for technology in TECHNOLOGIES},
    carrier_source_split=CARRIER_SOURCE_SPLIT,
    # id_by_product: CO2 (high purity), CO2 (low purity), CO2 captured -- negative sell gain = CO2 transport and storage cost.
    co2_transport_storage_by_product_ids=frozenset({1, 2, 9}),
    sector_ids=frozenset({501}),
)
