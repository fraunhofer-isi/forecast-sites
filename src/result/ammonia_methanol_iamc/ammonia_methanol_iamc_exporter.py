# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

"""
Export ammonia/methanol technology results to IAMC format.

Production and route-share use UpstreamSourceProductionAttributor (see that module's docstring
for why ammonia/methanol need upstream precursor-carrier tracing rather than the generic
SectorTechnologyAttributor.attribute_production used by steel).

Production, final energy and investments are exported with a PRODUCT-qualified variable name
("Ammonia|SMR|...", not steel's "{technology}|...") rather than reusing sector_iamc_exporter's
generic _export_production/_export_final_energy/_export_investments as-is: steel's technology
names are unique across its whole taxonomy, so the bare technology name is enough to identify a
variable, but ammonia and methanol each have their own "Hydrogen-derived" route (same display
label, different product) -- without the product qualifier those two routes' values would collide
under the same variable string and get silently summed together by pivot_iamc_wide_table. Route
share and production cost are unaffected (they already key by 'product' and 'route' as separate
columns, not a merged variable string) and are reused directly from sector_iamc_exporter.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pandas as pd

from result.ammonia_methanol_iamc.ammonia_methanol_technology import (
    AMMONIA_IMPORTED_ROUTE_LABEL,
    AMMONIA_METHANOL_SECTOR_CONFIG,
    AMMONIA_PRECURSOR_CARRIER_IDS,
    AMMONIA_PRODUCT_ID,
    AMMONIA_PRODUCT_PROCESS_IDS,
    AMMONIA_ROUTE_PROCESSES,
    METHANOL_IMPORTED_ROUTE_LABEL,
    METHANOL_PRECURSOR_CARRIER_IDS,
    METHANOL_PRODUCT_ID,
    METHANOL_PRODUCT_PROCESS_IDS,
    METHANOL_ROUTE_PROCESSES,
)
from result.ammonia_methanol_iamc.upstream_source_production_attributor import UpstreamSourceProductionAttributor
from result.iamc_formatter import IamcExportConfig, build_iamc_long_table, pivot_iamc_wide_table, save_iamc_table
from result.iamc_mappings import FORECAST_MODEL_NAME, region_name_to_iamc_code, resolve_scenario_name
from result.sector_iamc.sector_iamc_exporter import (
    export_production_cost,
    export_production_cost_breakdown,
    export_route_share,
    export_sold_co_products,
    read_scenario_table,
)
from result.sector_iamc.sector_production_cost_attributor import SectorProductionCostAttributor
from result.sector_iamc.sector_production_cost_breakdown import SectorProductionCostBreakdown
from result.sector_iamc.sector_technology_attributor import SectorTechnologyAttributor
from utils import data_frame_utils

GJ_TO_PJ = 1_000_000.0
TONS_TO_MT = 1_000_000.0
EUR_TO_MILLION_EUR = 1_000_000.0


def export_ammonia_methanol_iamc(id_scenario: int, simulation_options) -> None:
    output_path = Path(simulation_options['output_directory'])
    database_path = output_path / 'output.sqlite'
    if not database_path.is_file():
        return

    tech_attributor = SectorTechnologyAttributor(AMMONIA_METHANOL_SECTOR_CONFIG)
    if not tech_attributor.has_sector_data(database_path):
        return

    scenario_name = resolve_scenario_name(id_scenario, read_scenario_table(database_path))
    region_names = _read_region_names(database_path)

    ammonia_attributor = UpstreamSourceProductionAttributor(
        product_id=AMMONIA_PRODUCT_ID,
        product_process_ids=AMMONIA_PRODUCT_PROCESS_IDS,
        route_processes=AMMONIA_ROUTE_PROCESSES,
        precursor_carrier_ids=AMMONIA_PRECURSOR_CARRIER_IDS,
        imported_route_label=AMMONIA_IMPORTED_ROUTE_LABEL,
    )
    methanol_attributor = UpstreamSourceProductionAttributor(
        product_id=METHANOL_PRODUCT_ID,
        product_process_ids=METHANOL_PRODUCT_PROCESS_IDS,
        route_processes=METHANOL_ROUTE_PROCESSES,
        precursor_carrier_ids=METHANOL_PRECURSOR_CARRIER_IDS,
        imported_route_label=METHANOL_IMPORTED_ROUTE_LABEL,
    )
    production = ammonia_attributor.attribute(database_path, id_scenario) + methanol_attributor.attribute(
        database_path, id_scenario
    )
    if production:
        _export_production(production, output_path, scenario_name, region_names)
        export_route_share(AMMONIA_METHANOL_SECTOR_CONFIG, production, output_path, scenario_name, region_names)

    final_energy = tech_attributor.attribute_final_energy(database_path, id_scenario)  # weights the cost breakdown

    sold_carriers = tech_attributor.attribute_sold_carriers(database_path, id_scenario)
    if sold_carriers:
        export_sold_co_products(AMMONIA_METHANOL_SECTOR_CONFIG, sold_carriers, output_path, scenario_name, region_names)

    investments = tech_attributor.attribute_investments(database_path, id_scenario)
    if investments:
        _export_investments(investments, output_path, scenario_name, region_names)

    cost_attributor = SectorProductionCostAttributor(
        list(AMMONIA_METHANOL_SECTOR_CONFIG.product_ids.values()),
        AMMONIA_METHANOL_SECTOR_CONFIG.co2_transport_storage_by_product_ids,
    )
    production_cost = cost_attributor.attribute_production_cost(database_path, id_scenario)
    if production_cost:
        export_production_cost(AMMONIA_METHANOL_SECTOR_CONFIG, production_cost, output_path, scenario_name, region_names)

        # Routes are attributed upstream here (see module docstring), so the by-technology cost
        # split uses that route attribution of production as its output.
        by_product, by_technology = SectorProductionCostBreakdown(AMMONIA_METHANOL_SECTOR_CONFIG).breakdown(
            database_path, id_scenario, final_energy=final_energy, technology_production=production or None
        )
        for rows, by_tech in ((by_product, False), (by_technology, True)):
            export_production_cost_breakdown(
                AMMONIA_METHANOL_SECTOR_CONFIG, rows, output_path, scenario_name, region_names, by_technology=by_tech
            )


def _product_label(product_id: int) -> str:
    return AMMONIA_METHANOL_SECTOR_CONFIG.commodity_labels.get(product_id, f'Product {product_id}')


def _export_production(data, output_directory, scenario_name, region_names) -> None:
    rows = []
    for attr in data:
        region_name = region_names.get(attr.id_region, f'Region {attr.id_region}')
        rows.append(
            {
                'scenario': scenario_name,
                'region': region_name,
                'product': _product_label(attr.technology.product_id),
                'route': AMMONIA_METHANOL_SECTOR_CONFIG.technology_label(attr.technology.name),
                'year': f'Y{attr.year}',
                'value_t': attr.value,
            }
        )

    iamc_config = IamcExportConfig(model=FORECAST_MODEL_NAME, scenario=scenario_name)
    long_df = build_iamc_long_table(
        rows,
        config=iamc_config,
        region_mapper=region_name_to_iamc_code,
        variable_mapper=lambda row: f'{row["product"]}|{row["route"]}',
        value_mapper=lambda row: ('Mt/year', float(row['value_t']) / TONS_TO_MT),
    )
    wide_df = pivot_iamc_wide_table(long_df, variable_column_name='variable')
    save_iamc_table(wide_df, output_directory, AMMONIA_METHANOL_SECTOR_CONFIG.table_name('production'))


def _export_investments(data, output_directory, scenario_name, region_names) -> None:
    rows = []
    for attr in data:
        region_name = region_names.get(attr.id_region, f'Region {attr.id_region}')
        rows.append(
            {
                'scenario': scenario_name,
                'region': region_name,
                'product': _product_label(attr.technology.product_id),
                'route': AMMONIA_METHANOL_SECTOR_CONFIG.technology_label(attr.technology.name),
                'year': f'Y{attr.year}',
                'value_eur': attr.value,
            }
        )

    iamc_config = IamcExportConfig(model=FORECAST_MODEL_NAME, scenario=scenario_name)
    long_df = build_iamc_long_table(
        rows,
        config=iamc_config,
        region_mapper=region_name_to_iamc_code,
        variable_mapper=lambda row: f'{row["product"]}|{row["route"]}|Investment',
        value_mapper=lambda row: ('Million EUR/year', float(row['value_eur']) / EUR_TO_MILLION_EUR),
    )
    wide_df = pivot_iamc_wide_table(long_df, variable_column_name='variable')
    save_iamc_table(wide_df, output_directory, AMMONIA_METHANOL_SECTOR_CONFIG.table_name('investments'))


def _read_region_names(database_path: Path) -> dict[int, str]:
    with closing(sqlite3.connect(database_path)) as conn, conn:
        regions = pd.read_sql_query('SELECT * FROM id_region', conn)
    return data_frame_utils.id_name_mapping(regions, 'region')
