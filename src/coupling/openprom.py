# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

"""
Read OPEN-PROM result exports (energy carrier prices of industry, biomass use of industry).

Source file (not part of the repository, see resources/model_results/README.md): an Excel file in IAMC
format with the sheets
- "Prices": Price|Final Energy|Industry|<sector>|<carrier> in k$2015/toe, and the primary energy
  price Price|Primary Energy|Crude Oil and Feedstocks,
- "FinalEnergyBiomass": Final Energy|Industry|<sector>|Biomass and Waste in Mtoe,
with the columns Model, Scenario, Region, Variable, Unit and one column per year. EU countries are
ISO3 codes (DEU, FRA, ...).
"""

from __future__ import annotations

from functools import lru_cache
from typing import TYPE_CHECKING

import pandas as pd

if TYPE_CHECKING:
    from pathlib import Path

PRICES_SHEET = 'Prices'
FINAL_ENERGY_BIOMASS_SHEET = 'FinalEnergyBiomass'
CRUDE_OIL_AND_FEEDSTOCKS = 'Crude Oil and Feedstocks'

GJ_PER_TOE = 41.868

# OPEN-PROM industry sectors that cover the sectors of the Transience database.
INDUSTRY_SECTORS = ('Chemicals', 'Iron and Steel', 'Non Metallic Minerals', 'Paper and Pulp')

# OPEN-PROM region (ISO3) -> id_region of the Transience database. Other OPEN-PROM regions are
# non-EU macro-regions without a model region.
ISO3_TO_REGION_ID = {
    'AUT': 1, 'BEL': 2, 'CYP': 3, 'CZE': 4, 'DNK': 5, 'EST': 6, 'FIN': 7, 'FRA': 8, 'DEU': 9,
    'GRC': 10, 'HUN': 11, 'IRL': 12, 'ITA': 13, 'LVA': 14, 'LTU': 15, 'LUX': 16, 'MLT': 17,
    'NLD': 18, 'POL': 19, 'PRT': 20, 'SVK': 21, 'SVN': 22, 'ESP': 23, 'SWE': 24, 'GBR': 25,
    'ROU': 26, 'BGR': 27, 'HRV': 32,
}  # fmt: skip


@lru_cache(maxsize=8)
def _load_sheet(results_file: str, sheet_name: str) -> pd.DataFrame:
    df = pd.read_excel(results_file, sheet_name=sheet_name)
    # Excel stores year headers as numbers; pandas reads them as int or float columns.
    return df.rename(columns={column: int(column) for column in df.columns if isinstance(column, (int, float))})


def read_variable(results_file: str | Path, sheet_name: str, variable: str, region: str) -> dict[int, float]:
    """Return {year: value} of one variable and region in the sheet's own unit; KeyError if there is no such row."""
    df = _load_sheet(str(results_file), sheet_name)
    rows = df[(df['Region'] == region) & (df['Variable'] == variable)]
    if rows.empty:
        message = f'{sheet_name!r}: no row for variable {variable!r} and region {region!r}'
        raise KeyError(message)
    row = rows.iloc[0]
    return {column: float(row[column]) for column in df.columns if isinstance(column, int) and pd.notna(row[column])}


def read_price(results_file: str | Path, industry_sector: str, carrier: str, region: str) -> dict[int, float]:
    """Return {year: price} in k$2015/toe of one carrier for one industry sector and region."""
    if carrier == CRUDE_OIL_AND_FEEDSTOCKS:
        variable = f'Price|Primary Energy|{CRUDE_OIL_AND_FEEDSTOCKS}'  # no industry sector of its own
    else:
        variable = f'Price|Final Energy|Industry|{industry_sector}|{carrier}'
    return read_variable(results_file, PRICES_SHEET, variable, region)


def read_biomass_use_in_gj(results_file: str | Path, industry_sector: str, region: str) -> dict[int, float]:
    """Return {year: GJ} of the biomass and waste use of one industry sector and region."""
    variable = f'Final Energy|Industry|{industry_sector}|Biomass and Waste'
    values = read_variable(results_file, FINAL_ENERGY_BIOMASS_SHEET, variable, region)
    return {year: value * 1e6 * GJ_PER_TOE for year, value in values.items()}
