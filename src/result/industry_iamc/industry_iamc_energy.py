# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

"""
Final energy and non-energy use of industry per sector, product and route (variables of the OPEN-PROM IAMC template).

The basis is the purchased amount of each energy carrier. Final Energy|Industry|... is the part used as energy,
Final Energy|Non-Energy Use|... the part used as feedstock; together they are the purchases. A purchase is
labelled by the process that first consumes it, so a feedstock that is used as energy carrier in a later process
stays non-energy use at its purchase.

The route of a purchase follows the supply chain of the unit (SectorTechnologyAttributor). The fuel behind the
carriers a unit sells (hydrogen, derived gases, steam) is not part of a route; it is reported under the route
CO_PRODUCT_ROUTE, so that routes add up to the product, products to the sector and the sector to the purchases.
"""

from __future__ import annotations

import logging
import sqlite3
from contextlib import closing
from typing import TYPE_CHECKING

import pandas as pd

from result.industry_iamc.industry_iamc_mapping import (
    CO_PRODUCT_ROUTE,
    FUEL_NAMES,
    OTHER_FUEL,
    PRODUCT_LABELS,
    ROUTE_LABELS,
    SECTORS,
)
from result.sector_iamc.model_years import detect_years, year_columns
from result.sector_iamc.sector_technology_attributor import SectorTechnologyAttributor

if TYPE_CHECKING:
    from pathlib import Path

    from result.sector_iamc.sector_config import SectorConfig

FINAL_ENERGY = 'Final Energy|Industry'
NON_ENERGY_USE = 'Final Energy|Non-Energy Use'
ENERGY_UNIT = 'EJ/yr'
GJ_PER_EJ = 1e9
MIN_GJ = 1.0  # smaller amounts are numerical noise of the LP solution

COLUMNS = ['id_region', 'sector', 'product', 'route', 'fuel', 'non_energy', 'year', 'gj']


def read_energy(database_path: Path, scenario_id: int, configs: list[SectorConfig]) -> pd.DataFrame:
    """Return the purchases of all configured sectors as COLUMNS: per region, sector, product, route, fuel, use and year."""
    frames = []
    for config in configs:
        attributions = SectorTechnologyAttributor(config).attribute_final_energy(database_path, scenario_id)
        labelled = _label_attributions(config, attributions)
        frames.append(labelled)
        frames.append(_co_product_purchases(config, labelled, database_path, scenario_id))
    energy = pd.concat([frame for frame in frames if not frame.empty], ignore_index=True)
    energy = energy.groupby([column for column in COLUMNS if column != 'gj'], as_index=False)['gj'].sum()
    _warn_about_unmapped_carriers(energy)
    return energy[COLUMNS]


def sector_name(config: SectorConfig) -> str:
    return SECTORS[min(config.sector_ids)][0]


def route_label(config: SectorConfig, technology_name: str) -> str:
    """Return the route of the template for a technology name of a sector configuration; keeps a "-CCS" suffix."""
    base = technology_name.removesuffix('-CCS')
    label = ROUTE_LABELS.get(config.sector_name, {}).get(base) or config.technology_label(base)
    return f'{label}-CCS' if technology_name.endswith('-CCS') else label


def routes_of(config: SectorConfig) -> list[tuple[str, str]]:
    """Return every (product, route) a sector configuration can report, including its CCS variants."""
    pairs = set()
    for base in set(config.process_to_technology.values()):
        product = PRODUCT_LABELS[config.sector_name][config.product_ids[config.technology_to_product_key[base]]]
        pairs.add((product, route_label(config, base)))
        if config.ccs_process_ids and base in config.ccs_variant_of:
            pairs.add((product, route_label(config, config.ccs_variant_of[base])))
    return sorted(pairs)


def _label_attributions(config: SectorConfig, attributions: list) -> pd.DataFrame:
    rows = [
        (
            a.id_region,
            a.id_production_unit,
            a.year,
            a.id_energy_carrier,
            a.value,
            a.non_energy,
            a.technology.name,
            a.technology.product_id,
        )
        for a in attributions
    ]
    frame = pd.DataFrame(
        rows, columns=['id_region', 'id_production_unit', 'year', 'carrier', 'gj', 'non_energy', 'technology', 'product_id']
    )
    products = PRODUCT_LABELS[config.sector_name]
    frame['sector'] = sector_name(config)
    frame['product'] = [products.get(int(i), f'Product {i}') for i in frame['product_id']]
    frame['route'] = [route_label(config, name) for name in frame['technology']]
    frame['fuel'] = frame['carrier'].map(FUEL_NAMES).fillna(OTHER_FUEL)
    return frame


def _co_product_purchases(config: SectorConfig, labelled: pd.DataFrame, database_path: Path, scenario_id: int) -> pd.DataFrame:
    """Purchases of the sector's units that no route took: the fuel behind sold carriers, as route CO_PRODUCT_ROUTE."""
    purchases = _read_unit_purchases(config, database_path, scenario_id)
    if purchases.empty:
        return pd.DataFrame(columns=[*COLUMNS, 'id_production_unit', 'carrier'])
    keys = ['id_region', 'id_production_unit', 'carrier', 'year']
    attributed = labelled.assign(ne_gj=labelled['gj'].where(labelled['non_energy'], 0.0)).groupby(keys)[['gj', 'ne_gj']].sum()
    merged = purchases.join(attributed.rename(columns={'gj': 'taken', 'ne_gj': 'taken_ne'}), on=keys).fillna(
        {'taken': 0.0, 'taken_ne': 0.0}
    )
    merged['residual'] = (merged['purchased'] - merged['taken']).clip(lower=0.0)
    merged = merged[merged['residual'] >= MIN_GJ]
    ne_share = (merged['taken_ne'] / merged['taken'].where(merged['taken'] > 0)).fillna(0.0)
    products = PRODUCT_LABELS[config.sector_name]
    first_product = next(iter(products.values()))
    frames = []
    for non_energy, gj in ((False, merged['residual'] * (1 - ne_share)), (True, merged['residual'] * ne_share)):
        part = merged[['id_region', 'id_production_unit', 'carrier', 'year', 'id_sector']].copy()
        part['gj'] = gj
        part['non_energy'] = non_energy
        frames.append(part[part['gj'] > 0])
    frame = pd.concat(frames, ignore_index=True)
    frame['sector'] = sector_name(config)
    frame['product'] = [SECTORS[int(i)][1] or first_product for i in frame['id_sector']]
    frame['route'] = CO_PRODUCT_ROUTE
    frame['fuel'] = frame['carrier'].map(FUEL_NAMES).fillna(OTHER_FUEL)
    return frame


def _read_unit_purchases(config: SectorConfig, database_path: Path, scenario_id: int) -> pd.DataFrame:
    years = detect_years(database_path)
    columns = ', '.join(f'p.{column}' for column in year_columns(years))
    sectors = ', '.join(str(int(i)) for i in config.sector_ids)
    query = (
        f'SELECT p.id_region, p.id_production_unit, p.id_energy_carrier AS carrier, u.id_sector, {columns} '
        'FROM production_unit_energy_carrier_purchased_amount_in_gj p JOIN production_unit u '
        f'ON u.id_production_unit = p.id_production_unit WHERE p.id_scenario = ? AND u.id_sector IN ({sectors})'
    )
    with closing(sqlite3.connect(database_path)) as conn, conn:
        try:
            frame = pd.read_sql_query(query, conn, params=(scenario_id,))
        except (sqlite3.OperationalError, pd.errors.DatabaseError):
            return pd.DataFrame()
    long_df = frame.melt(
        id_vars=['id_region', 'id_production_unit', 'carrier', 'id_sector'], var_name='column', value_name='purchased'
    )
    long_df['year'] = long_df['column'].str.removeprefix('Y').astype(int)
    return long_df.drop(columns='column')


def _warn_about_unmapped_carriers(energy: pd.DataFrame) -> None:
    other = energy[(energy['fuel'] == OTHER_FUEL) & (energy['gj'] > 0)]
    if not other.empty:
        logging.warning('IAMC export: purchased energy carriers without an energy form are reported as "%s".', OTHER_FUEL)


def energy_values(energy: pd.DataFrame) -> pd.DataFrame:
    """Return the variables of all three levels as id_region, variable, year, value (EJ/yr)."""
    frames = []
    levels = (
        ['sector', 'product', 'route', 'fuel'],
        ['sector', 'product', 'fuel'],
        ['sector', 'fuel'],
    )
    for non_energy, prefix in ((False, FINAL_ENERGY), (True, NON_ENERGY_USE)):
        used = energy[energy['non_energy'] == non_energy]
        for level in levels:
            grouped = used.groupby(['id_region', *level, 'year'], as_index=False)['gj'].sum()
            variable = prefix
            for column in level:
                variable = variable + '|' + grouped[column]
            frames.append(
                pd.DataFrame(
                    {
                        'id_region': grouped['id_region'],
                        'variable': variable,
                        'year': grouped['year'],
                        'value': grouped['gj'] / GJ_PER_EJ,
                    }
                )
            )
    return pd.concat(frames, ignore_index=True)


def energy_variables(configs: list[SectorConfig]) -> list[str]:
    """Return every energy variable the configured sectors can report, for the zero-filled output."""
    fuels = sorted(set(FUEL_NAMES.values()))
    variables = []
    for prefix in (FINAL_ENERGY, NON_ENERGY_USE):
        for config in configs:
            sector = sector_name(config)
            routes = routes_of(config)
            if config.sector_name in {'olefins', 'ammonia_methanol'}:
                routes += [(product, CO_PRODUCT_ROUTE) for product in sorted(set(PRODUCT_LABELS[config.sector_name].values()))]
            for fuel in fuels:
                variables.append(f'{prefix}|{sector}|{fuel}')
                variables.extend(f'{prefix}|{sector}|{product}|{fuel}' for product in {product for product, _ in routes})
                variables.extend(f'{prefix}|{sector}|{product}|{route}|{fuel}' for product, route in routes)
    return list(dict.fromkeys(variables))
