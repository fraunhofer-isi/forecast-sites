# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

"""
Read the steel flows of REMIND-MFA and EU-MFA and set the steel production mandates of a dataset.

Source files (not part of the repository, see resources/model_results/README.md):
- REMIND-MFA: one CSV per flow, "<source>__<target>.csv", columns Time, Region, value (t). Regions are
  REMIND's macro-regions; EUR is the European Union and the United Kingdom.
- EU-MFA: one CSV per flow, "<source>__<target>.csv", columns region, time, (sector,) intermediate,
  product, element, value (kt). Region "EU27+1" (EU27 and the United Kingdom), element "All" = steel.

The mandates are the columns minimum_export_{start,interim,end}_year_in_t of
production_unit_product_mapping_in_t; their years are the start, interim and end year of the run.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pandas as pd

if TYPE_CHECKING:
    from pathlib import Path

PRIMARY_STEEL = 121  # Raw steel hot (BF-BOF, DRI)
SECONDARY_STEEL = 123  # Raw steel hot secondary (scrap EAF)

MANDATE_COLUMNS = {
    'start': 'minimum_export_start_year_in_t',
    'interim': 'minimum_export_interim_year_in_t',
    'end': 'minimum_export_end_year_in_t',
}

# EU27 and the United Kingdom (REMIND's EUR, EU-MFA's EU27+1), as named in id_region.
EU27_AND_UK = frozenset({
    'Austria', 'Belgium', 'Bulgaria', 'Croatia', 'Cyprus', 'Czech_Republic', 'Denmark', 'Estonia', 'Finland',
    'France', 'Germany', 'Greece', 'Hungary', 'Ireland', 'Italy', 'Latvia', 'Lithuania', 'Luxembourg', 'Malta',
    'Netherlands', 'Poland', 'Portugal', 'Romania', 'Slovakia', 'Slovenia', 'Spain', 'Sweden', 'United Kingdom',
})  # fmt: skip

KT_TO_T = 1000.0


def read_remind_flow(results_dir: Path, flow_name: str, region: str, years: list[int]) -> dict[int, float]:
    """Return {year: t} of a REMIND-MFA flow for one region; ValueError if a year is missing."""
    path = results_dir / f'{flow_name}.csv'
    df = pd.read_csv(path)
    rows = df[(df['Region'] == region) & (df['Time'].isin(years))]
    missing = sorted(set(years) - set(rows['Time']))
    if missing:
        message = f'{path.name}: region {region!r} has no data for the years {missing}'
        raise ValueError(message)
    return {int(year): float(value) for year, value in zip(rows['Time'], rows['value'], strict=True)}


def read_eumfa_total(results_dir: Path, flow_name: str, years: list[int], element: str = 'All') -> dict[int, float]:
    """Return {year: t} of an EU-MFA flow, summed over sectors and products; ValueError if a year is missing."""
    path = results_dir / f'{flow_name}.csv'
    df = pd.read_csv(path)
    totals = df[df['element'] == element].groupby('time')['value'].sum()
    missing = [year for year in years if year not in totals.index]
    if missing:
        message = f'{path.name}: no data for the years {missing}'
        raise ValueError(message)
    return {year: float(totals[year]) * KT_TO_T for year in years}


def units_in_regions(dataset: dict[str, pd.DataFrame], region_names: frozenset[str]) -> set[int]:
    """Return the production units at sites in the named regions."""
    regions = dataset['id_region']
    region_ids = set(regions.loc[regions['name'].isin(region_names), 'id'])
    sites = dataset['site']
    site_ids = set(sites.loc[sites['id_region'].isin(region_ids), 'id_site'])
    units = dataset['production_unit']
    return set(units.loc[units['id_site'].isin(site_ids), 'id_production_unit'])


def capacity_weights(dataset: dict[str, pd.DataFrame], product_id: int) -> pd.Series:
    """Return the capacity of each production unit for a product: the max execution count of the processes making it."""
    outputs = dataset['process_product_output_in_t_per_process_count']
    makers = set(outputs.loc[outputs['id_product'] == product_id, 'id_process'])
    sub_units = dataset['sub_production_unit']
    return sub_units[sub_units['id_process'].isin(makers)].groupby('id_production_unit')['max_process_execution_count'].sum()
