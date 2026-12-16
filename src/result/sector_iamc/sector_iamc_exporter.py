# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

"""
Export a sector's technology results to IAMC format, given a SectorConfig.

A sector plugs in by building a SectorConfig (see steel_iamc/steel_technology.py for a worked
example) and adding it to configured_sectors.SECTOR_CONFIGS. Produces:
- {sector}_sold_co_products: energy carriers sold by the routes (e.g. blast furnace gas), by technology
- {sector}_production: production by technology
- {sector}_route_share_by_region_in_percent: each technology's share (%) of its product's
  total production, by region
- {sector}_investments: investment costs by technology
- {sector}_production_cost: average production cost (EUR/t) by product
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import TYPE_CHECKING

import pandas as pd

from result.iamc_formatter import (
    IamcExportConfig,
    build_iamc_long_table,
    pivot_iamc_wide_table,
    save_iamc_table,
    save_wide_table,
)
from result.iamc_mappings import (
    CARRIER_LABELS,
    FORECAST_MODEL_NAME,
    region_name_to_iamc_code,
    resolve_scenario_name,
)
from result.sector_iamc.sector_production_cost_attributor import SectorProductionCostAttributor
from result.sector_iamc.sector_production_cost_breakdown import SectorProductionCostBreakdown
from result.sector_iamc.sector_technology_attributor import SectorTechnologyAttributor
from utils import data_frame_utils

if TYPE_CHECKING:
    from result.sector_iamc.sector_config import SectorConfig

GJ_TO_PJ = 1_000_000.0
TONS_TO_MT = 1_000_000.0
EUR_TO_MILLION_EUR = 1_000_000.0
ROUTE_SHARE_MIN_VALUE = 1e-9  # below this, a product's total production is treated as zero


def export_sector_iamc(id_scenario: int, simulation_options, config: SectorConfig) -> None:
    """Export one sector's technology results of one scenario to IAMC format tables, per `config`."""
    output_path = Path(simulation_options['output_directory'])
    database_path = output_path / 'output.sqlite'

    if not database_path.is_file():
        return

    attributor = SectorTechnologyAttributor(config)
    if not attributor.has_sector_data(database_path):
        return

    scenario_name = resolve_scenario_name(id_scenario, read_scenario_table(database_path))
    region_names = _read_region_names(database_path)

    _export_all_data(config, attributor, database_path, id_scenario, output_path, scenario_name, region_names)


def read_scenario_table(database_path: Path) -> pd.DataFrame | None:
    """Read the id_scenario input table copied into output.sqlite; None if it is missing."""
    with closing(sqlite3.connect(database_path)) as conn, conn:
        try:
            return pd.read_sql_query('SELECT * FROM id_scenario', conn)
        except (sqlite3.OperationalError, pd.errors.DatabaseError):
            return None


def _read_region_names(database_path: Path) -> dict[int, str]:
    with closing(sqlite3.connect(database_path)) as conn, conn:
        regions = pd.read_sql_query('SELECT * FROM id_region', conn)
    return data_frame_utils.id_name_mapping(regions, 'region')


def _export_all_data(
    config: SectorConfig,
    attributor: SectorTechnologyAttributor,
    database_path: Path,
    scenario_id: int,
    output_path: Path,
    scenario_name: str,
    region_names: dict[int, str],
) -> None:
    # The energy of the routes goes to industry_iamc (industry_iamc_energy); here it only weights the cost breakdown.
    final_energy = attributor.attribute_final_energy(database_path, scenario_id)

    production = attributor.attribute_production(database_path, scenario_id)
    if production:
        _export_production(config, production, output_path, scenario_name, region_names)
        export_route_share(config, production, output_path, scenario_name, region_names)

    sold_carriers = attributor.attribute_sold_carriers(database_path, scenario_id)
    if sold_carriers:
        export_sold_co_products(config, sold_carriers, output_path, scenario_name, region_names)

    investments = attributor.attribute_investments(database_path, scenario_id)
    if investments:
        _export_investments(config, investments, output_path, scenario_name, region_names)

    cost_attributor = SectorProductionCostAttributor(
        list(config.product_ids.values()), config.co2_transport_storage_by_product_ids
    )
    production_cost = cost_attributor.attribute_production_cost(database_path, scenario_id)
    if production_cost:
        export_production_cost(config, production_cost, output_path, scenario_name, region_names)

        by_product, by_technology = SectorProductionCostBreakdown(config).breakdown(
            database_path, scenario_id, final_energy=final_energy
        )
        export_production_cost_breakdown(config, by_product, output_path, scenario_name, region_names, by_technology=False)
        export_production_cost_breakdown(config, by_technology, output_path, scenario_name, region_names, by_technology=True)


def export_sold_co_products(config, data, output_directory, scenario_name, region_names) -> None:
    """Export the energy carriers the sector's routes sell (e.g. blast furnace gas), by technology and carrier."""
    _export_carrier_table(
        config, data, output_directory, scenario_name, region_names, 'Sold Co-Product', config.table_name('sold_co_products')
    )


def _export_carrier_table(config, data, output_directory, scenario_name, region_names, category, table_name) -> None:
    rows = []
    for attr in data:
        region_name = region_names.get(attr.id_region, f'Region {attr.id_region}')
        fuel_label = CARRIER_LABELS.get(attr.id_energy_carrier, f'Carrier {attr.id_energy_carrier}')
        rows.append(
            {
                'scenario': scenario_name,
                'region': region_name,
                'technology': config.technology_label(attr.technology.name),
                'fuel': fuel_label,
                'year': f'Y{attr.year}',
                'value_gj': attr.value,
            }
        )

    iamc_config = IamcExportConfig(model=FORECAST_MODEL_NAME, scenario=scenario_name)
    long_df = build_iamc_long_table(
        rows,
        config=iamc_config,
        region_mapper=region_name_to_iamc_code,
        variable_mapper=lambda row: f'{row["technology"]}|{category}|{row["fuel"]}',
        value_mapper=lambda row: ('PJ/year', float(row['value_gj']) / GJ_TO_PJ),
    )
    wide_df = pivot_iamc_wide_table(long_df, variable_column_name='variable')
    save_iamc_table(wide_df, output_directory, table_name)


def _export_production(config, data, output_directory, scenario_name, region_names) -> None:
    rows = []
    for attr in data:
        region_name = region_names.get(attr.id_region, f'Region {attr.id_region}')
        rows.append(
            {
                'scenario': scenario_name,
                'region': region_name,
                'technology': config.technology_label(attr.technology.name),
                'year': f'Y{attr.year}',
                'value_t': attr.value,
            }
        )

    iamc_config = IamcExportConfig(model=FORECAST_MODEL_NAME, scenario=scenario_name)
    long_df = build_iamc_long_table(
        rows,
        config=iamc_config,
        region_mapper=region_name_to_iamc_code,
        variable_mapper=lambda row: f'{row["technology"]}|Production',
        value_mapper=lambda row: ('Mt/year', float(row['value_t']) / TONS_TO_MT),
    )
    wide_df = pivot_iamc_wide_table(long_df, variable_column_name='variable')
    save_iamc_table(wide_df, output_directory, config.table_name('production'))


def export_route_share(config, data, output_directory, scenario_name, region_names) -> None:
    """Each technology's share (%) of its product's total production, by region."""
    rows = []
    for attr in data:
        region_name = region_names.get(attr.id_region, f'Region {attr.id_region}')
        rows.append(
            {
                'scenario': scenario_name,
                'region': region_name_to_iamc_code(region_name),
                'product': config.commodity_labels.get(attr.technology.product_id, f'Product {attr.technology.product_id}'),
                'route': config.technology_label(attr.technology.name),
                'year': f'Y{attr.year}',
                'value_t': attr.value,
            }
        )

    index_columns = ['scenario', 'region', 'product', 'route']
    df = pd.DataFrame(rows, columns=[*index_columns, 'year', 'value_t'])
    if df.empty:
        return

    # Multiple production units can share the same (region, product, route, year) -- sum their
    # output FIRST, before computing shares, or multi-unit routes get silently averaged instead
    # of summed by pivot_table's default aggfunc.
    df = df.groupby([*index_columns, 'year'], as_index=False)['value_t'].sum()
    totals = df.groupby(['scenario', 'region', 'product', 'year'])['value_t'].transform('sum')
    df['share_in_percent'] = (df['value_t'] / totals * 100.0).where(totals > ROUTE_SHARE_MIN_VALUE, 0.0)

    wide_df = df.pivot_table(index=index_columns, columns='year', values='share_in_percent', aggfunc='sum').reset_index()
    wide_df.columns.name = None

    save_wide_table(wide_df, output_directory, config.table_name('route_share'), index_columns)


def _export_investments(config, data, output_directory, scenario_name, region_names) -> None:
    rows = []
    for attr in data:
        region_name = region_names.get(attr.id_region, f'Region {attr.id_region}')
        rows.append(
            {
                'scenario': scenario_name,
                'region': region_name,
                'technology': config.technology_label(attr.technology.name),
                'year': f'Y{attr.year}',
                'value_eur': attr.value,
            }
        )

    iamc_config = IamcExportConfig(model=FORECAST_MODEL_NAME, scenario=scenario_name)
    long_df = build_iamc_long_table(
        rows,
        config=iamc_config,
        region_mapper=region_name_to_iamc_code,
        variable_mapper=lambda row: f'{row["technology"]}|Investment',
        value_mapper=lambda row: ('Million EUR/year', float(row['value_eur']) / EUR_TO_MILLION_EUR),
    )
    wide_df = pivot_iamc_wide_table(long_df, variable_column_name='variable')
    save_iamc_table(wide_df, output_directory, config.table_name('investments'))


def export_production_cost_breakdown(config, rows, output_directory, scenario_name, region_names, *, by_technology: bool) -> None:
    """
    Average production cost (EUR/t) split into its components.

    Components: capex, opex, fuel (by carrier), materials and
    CO2 cost, by product - or by product and technology. The components add up to the 'Total'
    variable, which equals the matching '<product>|Production Cost' of the production-cost table.
    """
    if not rows:
        return
    table_rows = []
    for row in rows:
        product_label = config.commodity_labels.get(row.id_product, f'Product {row.id_product}')
        table_rows.append(
            {
                'region': region_names.get(row.id_region, f'Region {row.id_region}'),
                'year': f'Y{row.year}',
                'prefix': f'{product_label}|{config.technology_label(row.technology)}' if by_technology else product_label,
                'component': row.component,
                'value': row.cost_in_euro / row.production_in_t,
            }
        )

    iamc_config = IamcExportConfig(model=FORECAST_MODEL_NAME, scenario=scenario_name)
    long_df = build_iamc_long_table(
        table_rows,
        config=iamc_config,
        region_mapper=region_name_to_iamc_code,
        variable_mapper=lambda row: f'{row["prefix"]}|Production Cost|{row["component"]}',
        value_mapper=lambda row: ('EUR/t', float(row['value'])),
    )
    wide_df = pivot_iamc_wide_table(long_df, variable_column_name='variable')
    key = 'production_cost_breakdown_by_technology' if by_technology else 'production_cost_breakdown'
    save_iamc_table(wide_df, output_directory, config.table_name(key))


def export_production_cost(config, data, output_directory, scenario_name, region_names) -> None:
    """Average production cost (EUR/t) by product, excluding downstream emission cost."""
    rows = []
    for attr in data:
        region_name = region_names.get(attr.id_region, f'Region {attr.id_region}')
        product_label = config.commodity_labels.get(attr.id_product, f'Product {attr.id_product}')
        rows.append(
            {
                'scenario': scenario_name,
                'region': region_name,
                'product': product_label,
                'year': f'Y{attr.year}',
                'cost_in_euro': attr.cost_in_euro,
                'production_in_t': attr.production_in_t,
            }
        )

    iamc_config = IamcExportConfig(model=FORECAST_MODEL_NAME, scenario=scenario_name)
    long_df = build_iamc_long_table(
        rows,
        config=iamc_config,
        region_mapper=region_name_to_iamc_code,
        variable_mapper=lambda row: f'{row["product"]}|Production Cost',
        value_mapper=lambda row: ('EUR/t', float(row['cost_in_euro']) / float(row['production_in_t'])),
    )
    wide_df = pivot_iamc_wide_table(long_df, variable_column_name='variable')
    save_iamc_table(wide_df, output_directory, config.table_name('production_cost'))
