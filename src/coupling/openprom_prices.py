# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

"""
Couple a dataset to the price development of OPEN-PROM: a new scenario with OPEN-PROM's relative price changes.

Prices are used relatively, never as absolute values. For every region and OPEN-PROM carrier, the price
path of each OPEN-PROM industry sector (INDUSTRY_SECTORS) is turned into an index
index(year) = price(year) / price(reference year); the indices of the sectors are averaged (unweighted),
because the model has one price per region and carrier for all sectors. The index is interpolated
linearly between the OPEN-PROM years; it is 1 up to the reference year and constant after the last year.

The new scenario is a copy of the base scenario in every scenario table. Its purchase price of a mapped
carrier in a year after the reference year = the base scenario's price in the reference year x the index,
so the level (including taxes) stays the base scenario's and the development is OPEN-PROM's. Regions
OPEN-PROM does not cover and unmapped carriers keep the base scenario's prices. Optionally, the
availability of solid biomass is set to OPEN-PROM's biomass and waste use of the industry sectors (an
absolute value, interpolated).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

from coupling import openprom
from coupling.dataset import copy_dataset, read_table, write_table, year_columns

if TYPE_CHECKING:
    from pathlib import Path

PURCHASE_PRICE_TABLE = 'energy_carrier_purchase_price_in_euro_per_gj'
AVAILABILITY_TABLE = 'energy_carrier_availability_in_gj'
SOLID_BIOMASS = 12

# OPEN-PROM carrier -> id_energy_carrier of the Transience database, the groups of the IAMC fuel export
# (result/industry_iamc/industry_iamc_mapping.py). Carriers without an OPEN-PROM price keep the base price.
CARRIER_IDS = {
    'Electricity': [1],
    'Hard Coal, Coke and Other Solids': [3, 4],
    'Lignite': [5],
    'Natural Gas': [6],
    'Residual Fuel Oil': [8],
    'Other Gases': [9, 10, 9101],  # derived gases, stack gas, ethane
    'Biomass and Waste': [11, 12, 70, 240029],  # waste non-RES, solid biomass, lignin
    'Steam': [13],  # district heating
    'Hydrogen': [26, 1026],
    'Other Liquids': [54, 1054, 1056],  # methanol, renewable methanol, renewable ammonia
    'Liquefied Petroleum Gas': [240016],
    'Crude Oil and Feedstocks': [240017, 240018],  # naphtha, fossil oil
}


@dataclass(frozen=True)
class OpenPromCoupling:
    input_dir: Path
    output_dir: Path
    openprom_file: Path
    base_scenario: int
    target_scenario: int
    target_scenario_name: str = 'OPEN-PROM prices'
    reference_year: int = 2025  # year in which the index is 1: the start year of the run
    biomass_availability: bool = False
    industry_sectors: tuple[str, ...] = openprom.INDUSTRY_SECTORS
    carrier_ids: dict[str, list[int]] = field(default_factory=lambda: dict(CARRIER_IDS))
    iso3_to_region_id: dict[str, int] = field(default_factory=lambda: dict(openprom.ISO3_TO_REGION_ID))


def couple(config: OpenPromCoupling) -> None:
    """Write the coupled copy of config.input_dir to config.output_dir."""
    copy_dataset(config.input_dir, config.output_dir)
    _add_target_scenario(config)

    prices = read_table(config.output_dir, PURCHASE_PRICE_TABLE)
    years = year_columns(prices)
    reference_year = config.reference_year
    indices = {}
    for iso3, region_id in config.iso3_to_region_id.items():
        for carrier, carrier_ids in config.carrier_ids.items():
            index = average_price_index(config, iso3, carrier, reference_year, years)
            if index is not None:
                for carrier_id in carrier_ids:
                    indices[(region_id, carrier_id)] = index
    write_table(apply_price_indices(prices, config, indices, reference_year), config.output_dir, PURCHASE_PRICE_TABLE)
    logging.info('%s: OPEN-PROM price development applied to %d (region, carrier) pairs', PURCHASE_PRICE_TABLE, len(indices))

    if config.biomass_availability:
        _apply_biomass_availability(config)


def price_index(prices: dict[int, float], reference_year: int, years: list[int]) -> dict[int, float] | None:
    """Return {year: price(year) / price(reference year)} for every year of years; None if there is no valid reference price."""
    reference_price = prices.get(reference_year)
    if reference_price is None or not reference_price > 0:  # also catches NaN
        return None
    known = sorted(year for year in prices if year >= reference_year)
    index = np.interp(years, known, [prices[year] / reference_price for year in known])
    return {year: 1.0 if year <= reference_year else float(value) for year, value in zip(years, index, strict=True)}


def average_price_index(
    config: OpenPromCoupling, iso3: str, carrier: str, reference_year: int, years: list[int]
) -> dict[int, float] | None:
    """Return the unweighted average of the price indices of the industry sectors that have a price; None if none has one."""
    indices = []
    for sector in config.industry_sectors:
        try:
            prices = openprom.read_price(config.openprom_file, sector, carrier, iso3)
        except KeyError:
            continue
        index = price_index(prices, reference_year, years)
        if index is not None:
            indices.append(index)
    if not indices:
        return None
    return {year: float(np.mean([index[year] for index in indices])) for year in years}


def apply_price_indices(
    prices: pd.DataFrame, config: OpenPromCoupling, indices: dict[tuple[int, int], dict[int, float]], reference_year: int
) -> pd.DataFrame:
    """Set the target scenario's price = the base scenario's price in the reference year x index, after the reference year."""
    prices = prices.copy()
    base = prices[prices['id_scenario'] == config.base_scenario].set_index(['id_region', 'id_energy_carrier'])
    target = prices['id_scenario'] == config.target_scenario
    for (region_id, carrier_id), index in indices.items():
        if (region_id, carrier_id) not in base.index:
            continue
        reference_price = float(base.loc[(region_id, carrier_id), str(reference_year)])
        rows = target & (prices['id_region'] == region_id) & (prices['id_energy_carrier'] == carrier_id)
        for year, value in index.items():
            if year > reference_year:
                prices.loc[rows, str(year)] = round(reference_price * value, 6)
    return prices


def _add_target_scenario(config: OpenPromCoupling) -> None:
    """Copy the base scenario's rows of every scenario table to the target scenario and name it."""
    for path in sorted(config.output_dir.glob('*.csv')):
        df = read_table(config.output_dir, path.stem)
        if path.stem == 'id_scenario':
            df = df[df['id'] != config.target_scenario]
            df = pd.concat([df, pd.DataFrame({'id': [config.target_scenario], 'name': [config.target_scenario_name]})])
        elif 'id_scenario' in df.columns:
            copy = df[df['id_scenario'] == config.base_scenario].assign(id_scenario=config.target_scenario)
            df = pd.concat([df[df['id_scenario'] != config.target_scenario], copy], ignore_index=True)
        else:
            continue
        write_table(df, config.output_dir, path.stem)


def _apply_biomass_availability(config: OpenPromCoupling) -> None:
    availability = read_table(config.output_dir, AVAILABILITY_TABLE)
    years = year_columns(availability)
    target = (availability['id_scenario'] == config.target_scenario) & (availability['id_energy_carrier'] == SOLID_BIOMASS)
    updated = 0
    for iso3, region_id in config.iso3_to_region_id.items():
        total: dict[int, float] = {}
        for sector in config.industry_sectors:
            try:
                use = openprom.read_biomass_use_in_gj(config.openprom_file, sector, iso3)
            except KeyError:
                continue
            for year, value in use.items():
                total[year] = total.get(year, 0.0) + value
        rows = target & (availability['id_region'] == region_id)
        if not total or not rows.any():
            continue
        known = sorted(total)
        for year, value in zip(years, np.interp(years, known, [total[year] for year in known]), strict=True):
            availability.loc[rows, str(year)] = round(float(value), 6)
        updated += 1
    write_table(availability, config.output_dir, AVAILABILITY_TABLE)
    logging.info('%s: solid biomass availability set to the OPEN-PROM industry use in %d regions', AVAILABILITY_TABLE, updated)
