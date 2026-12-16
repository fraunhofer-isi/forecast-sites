# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

"""
Sector, product, route and energy form names of the industry IAMC export, for the ids of the Transience database.

The names follow the IAMC template of the OPEN-PROM team (sectors Iron and Steel, Non Metallic Minerals,
Chemicals & Petrochemicals, Paper and Pulp; energy forms of OPEN-PROM). Project-specific names: the products Lime and
Glass (Non Metallic Minerals), and the product High-Value Chemicals|Olefins in the production variables.
"""

from __future__ import annotations

from result.glass_iamc.glass_technology import FURNACES, PRODUCT_NAMES

CHEMICALS = 'Chemicals & Petrochemicals'
MINERALS = 'Non Metallic Minerals'

# id_sector -> (sector, product or None). The product is given where the sector of the database is a product of a
# sector of the template (cement, lime and glass of the minerals; ammonia, methanol and olefins of the chemicals).
SECTORS = {
    101: ('Iron and Steel', None),
    301: ('Paper and Pulp', None),
    401: (MINERALS, 'Cement'),
    402: (MINERALS, 'Lime'),
    403: (MINERALS, 'Glass'),
    501: (CHEMICALS, 'High-Value Chemicals'),
    502: (CHEMICALS, 'Ammonia'),
    503: (CHEMICALS, 'Methanol'),
}

OTHER_FUEL = 'Other'

# id_energy_carrier -> energy form of OPEN-PROM. Covers every carrier that can be purchased in the Transience
# database; a purchased carrier missing here is reported as OTHER_FUEL (with a warning).
FUEL_NAMES = {
    1: 'Electricity',
    3: 'Hard Coal, Coke and Other Solids',  # Hard coal
    4: 'Hard Coal, Coke and Other Solids',  # Coke
    5: 'Lignite',
    6: 'Natural Gas',
    8: 'Residual Fuel Oil',  # Heavy fuel oil
    9: 'Other Gases',  # Derived gases
    10: 'Other Gases',  # Stack gas
    9101: 'Other Gases',  # Ethane
    11: 'Biomass and Waste',  # Waste non-RES (low quality)
    70: 'Biomass and Waste',  # Waste non-RES (high quality)
    12: 'Biomass and Waste',  # Biomass solid
    240029: 'Biomass and Waste',  # Lignin
    13: 'Steam',  # District heating
    26: 'Hydrogen',
    1026: 'Hydrogen',  # Renewable H2
    54: 'Methanol',
    1054: 'Methanol',  # Renewable methanol
    1056: 'Other Liquids',  # Renewable ammonia
    240028: 'Other Liquids',  # UCO
    240016: 'Liquefied Petroleum Gas',
    240017: 'Crude Oil and Feedstocks',  # Naphtha
    240018: 'Crude Oil and Feedstocks',  # Fossil oil
    14: 'Solar',  # Solar energy
    15: 'Geothermal and other renewable sources',  # Ambient heat
    22: 'Geothermal and other renewable sources',  # Ambient heat ground
    23: 'Geothermal and other renewable sources',  # Ambient heat air
    24: 'Geothermal and other renewable sources',  # Other RES
}

# id_product -> product of the template, per sector configuration (SectorConfig.sector_name). Glass and paper are
# summed over their grades; pulp and paper are separate products (paper machines buy their pulp).
PRODUCT_LABELS = {
    'steel': {121: 'Primary Steel', 123: 'Secondary Steel'},
    'cement': {250: 'Cement'},
    'lime': {260: 'Lime'},
    'glass': {410: 'Glass', 411: 'Glass', 412: 'Glass'},
    'paper': {310: 'Pulp', 311: 'Pulp', 312: 'Pulp', 320: 'Paper', 321: 'Paper', 322: 'Paper'},
    'olefins': {611: 'High-Value Chemicals', 58001: 'High-Value Chemicals'},
    'ammonia_methanol': {501: 'Ammonia', 546: 'Methanol'},
}

# Technology names that are reported under another route name. A glass route is the furnace type, summed over the
# glass products.
ROUTE_LABELS = {
    'glass': {f'{furnace} {PRODUCT_NAMES[product]}': furnace for furnace, product in FURNACES.values()},
}

# Route of the fuel behind carriers that a unit sells (hydrogen, derived gases, steam): not attributed to a route.
CO_PRODUCT_ROUTE = 'Fuel of sold co-products'

# id_product -> production variable below "Production". Products of one name are summed.
# Pulp and paper are separate chains in the model: paper machines buy "Proxy pulp" (313), pulp mills
# deliver their pulp outward, so the energy of paper ends at the pulp it uses and is not counted twice.
PRODUCTION_NAMES = {
    121: 'Iron and Steel|Primary Steel',  # Raw steel hot
    123: 'Iron and Steel|Secondary Steel',  # Raw steel hot secondary
    250: f'{MINERALS}|Cement',  # Milled cement
    260: f'{MINERALS}|Lime',  # Quicklime
    410: f'{MINERALS}|Glass',  # Flat glass
    411: f'{MINERALS}|Glass',  # Container glass
    412: f'{MINERALS}|Glass',  # Special and other glass
    611: f'{CHEMICALS}|High-Value Chemicals|Olefins',  # ethylene, propylene and C4
    58001: f'{CHEMICALS}|High-Value Chemicals|BTX',  # Aromatics product
    501: f'{CHEMICALS}|Ammonia',
    546: f'{CHEMICALS}|Methanol',
    310: 'Paper and Pulp|Pulp',  # Mechanical pulp
    311: 'Paper and Pulp|Pulp',  # Chemical pulp
    312: 'Paper and Pulp|Pulp',  # Recycled pulp
    320: 'Paper and Pulp|Paper',  # Boards and packaging
    321: 'Paper and Pulp|Paper',  # Graphic paper
    322: 'Paper and Pulp|Paper',  # Special and other paper
}

# Additional totals below "Production": name -> the production names summed into it.
PRODUCTION_TOTALS = {
    f'{CHEMICALS}|High-Value Chemicals': [f'{CHEMICALS}|High-Value Chemicals|Olefins', f'{CHEMICALS}|High-Value Chemicals|BTX'],
}


def sector_levels(id_sector: int) -> list[str]:
    """Return the sector name and, for a sector of the database that is a product of a template sector, sector|product."""
    sector, product = SECTORS[id_sector]
    shared = sum(1 for other_sector, _ in SECTORS.values() if other_sector == sector) > 1
    return [sector, f'{sector}|{product}'] if shared and product else [sector]
