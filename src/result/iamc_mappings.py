# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

from __future__ import annotations

from typing import TYPE_CHECKING

from utils import data_frame_utils

if TYPE_CHECKING:
    import pandas as pd

FORECAST_MODEL_NAME = 'FORECAST'

REGION_NAME_TO_IAMC_CODE = {
    'Austria': 'AT',
    'Belgium': 'BE',
    'Bulgaria': 'BG',
    'Croatia': 'HR',
    'Cyprus': 'CY',
    'Czech Republic': 'CZ',
    'Czechia': 'CZ',
    'Denmark': 'DK',
    'Estonia': 'EE',
    'Finland': 'FI',
    'France': 'FR',
    'Germany': 'DE',
    'Greece': 'GR',
    'Hungary': 'HU',
    'Iceland': 'IS',
    'Ireland': 'IE',
    'Italy': 'IT',
    'Latvia': 'LV',
    'Liechtenstein': 'LI',
    'Lithuania': 'LT',
    'Luxembourg': 'LU',
    'Malta': 'MT',
    'Netherlands': 'NL',
    'Norway': 'NO',
    'Poland': 'PL',
    'Portugal': 'PT',
    'Romania': 'RO',
    'Serbia': 'RS',
    'Slovakia': 'SK',
    'Slovenia': 'SI',
    'Spain': 'ES',
    'Sweden': 'SE',
    'Switzerland': 'CH',
    'Turkey': 'TR',
    'United Kingdom': 'GB',
}


# id_energy_carrier -> display label. Carrier IDs are global across the whole multi-sector
# database (not specific to any one sector's SectorConfig), so this lives here rather than in
# any one sector's own module.
CARRIER_LABELS = {
    1: 'Electricity',
    2: 'Light fuel oil',
    3: 'Hard coal',
    4: 'Coke',
    5: 'Lignite',
    6: 'Natural Gas',
    7: 'Petroleum coke',
    8: 'Heavy fuel oil',
    9: 'Derived gases',
    10: 'Stack gas',
    11: 'Waste non-RES',
    12: 'Biomass solid',
    13: 'District heating',
    14: 'Solar energy',
    15: 'Ambient Heat',
    16: 'Pellets',
    17: 'Logs/Chips',
    18: 'Plant oil',
    19: 'Biogas',
    20: 'Waste RES',
    21: 'Geothermal',
    22: 'Ambient heat ground',
    23: 'Ambient heat air',
    24: 'Other RES',
    25: 'Biofuels liquid',
    26: 'Hydrogen',
    27: 'Methane RES',
    54: 'Methanol',
    64: 'Syngas',
    65: 'Carbon Monoxide',
    1026: 'Renewable H2',
    1054: 'Renewable Methanol',
    1056: 'Renewable Ammonia',
    1065: 'Renewable CO',
    31: 'Steam low <150°C',
    32: 'Steam mid >150, <200°C',
    33: 'Steam high >200°C',
    41: 'Heat <100°C',
    42: 'Heat 100-200°C',
    43: 'Heat 200-500 °C',
    44: 'Heat 500-1000 °C',
    45: 'Heat >1000 °C',
    46: 'Heat cold >0°C',
    51: 'Naphta',
    52: 'Ethanol',
}

# Carrier outputs that are not energy: flue gas only exists so that CCS can capture its CO2. They take no
# share of a process's inputs in the final energy attribution and are not reported as sold co-products.
NON_ENERGY_CARRIER_IDS = frozenset({11301})  # Flue gas CO2 capturable

# CO2 by-products (high and low purity, captured, captured renewable): passed on, e.g. to methanol
# synthesis, without a share of the producer's energy use.
CO2_BY_PRODUCT_IDS = frozenset({1, 2, 9, 1003})

# By-products that couple a feedstock module to its capacity process (e.g. 1010 "Steam cracker feedstock
# module" -> "Steam cracker" furnace). They are no material flow: the capacity process serves the
# modules that produce its link (see UpstreamChainBuilder).
LINK_BY_PRODUCT_IDS = frozenset({721, *range(1005, 1024), 1025, 1028, 1029, 1030, 1032, 1033, 1034})

ISO_CODE_LENGTH = 2


def region_name_to_iamc_code(region_name: str) -> str:
    # Region names may use underscores instead of spaces; normalize before lookup.
    normalized_name = region_name.strip().replace('_', ' ')
    if len(normalized_name) == ISO_CODE_LENGTH and normalized_name.isupper():
        return normalized_name

    iamc_code = REGION_NAME_TO_IAMC_CODE.get(normalized_name)
    if iamc_code is None:
        msg = f"No IAMC region mapping configured for '{region_name}'."
        raise KeyError(msg)
    return iamc_code


def resolve_scenario_name(id_scenario: int, scenario_df: pd.DataFrame | None) -> str:
    """Resolve the human-readable scenario name, falling back to id_scenario's string form."""
    if scenario_df is not None and not scenario_df.empty:
        key = data_frame_utils.id_column(scenario_df, 'scenario')
        matching_rows = scenario_df[scenario_df[key] == id_scenario]
        if not matching_rows.empty:
            return str(matching_rows.iloc[0]['name'])

    return str(id_scenario)
