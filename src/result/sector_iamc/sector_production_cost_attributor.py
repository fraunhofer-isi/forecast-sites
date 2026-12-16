# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

"""
Allocate production-unit-level cost to a sector's products.

The result is an average EUR/t cost by
product/region/year. Generic counterpart of what used to be steel-only logic in
steel_production_cost_attributor.py -- parameterized by product_ids instead of a hardcoded
import, the allocation algorithm itself is unchanged.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pandas as pd

from result.sector_iamc.model_years import DEFAULT_YEARS, detect_years, optional_year_columns_sql, year_columns

if TYPE_CHECKING:
    from pathlib import Path

# Process-level cost tables (grouped by region/production_unit, summed across
# sub_production_unit/process). These are genuine per-process costs with no netting
# concerns. Deliberately NOT process_production_cost_in_euro or
# process_carrier_cost_in_euro_per_process_count: those charge a process's full gross
# feedstock/carrier consumption at the input's nominal price, including intermediate
# products (e.g. pig iron) that are priced at a prohibitive placeholder (1,000,000 EUR/t)
# specifically to block the optimizer from "buying" them on the market - when a site makes
# its own pig iron, that gross charge is never netted against the matching internal
# production credit at this granularity and inflates cost by orders of magnitude.
PROCESS_LEVEL_COST_TABLES = (
    'process_annuity_on_investment_in_euro',
    'process_opex_in_euro',
    'process_direct_emission_cost_in_euro',
)

# Process-level cost tables that result files written by older model versions do not have;
# a missing table (or year column) counts as zero. process_repair_cost_in_euro is the annual
# repair cost of plants running past their lifetime and is part of the discounted total cost
# just like the annuity, so it belongs to the production cost the same way.
OPTIONAL_PROCESS_LEVEL_COST_TABLES = ('process_repair_cost_in_euro',)

# process_direct_emission_cost_in_euro charges a CCS process's full pre-capture emissions
# (the capture rate only shows up in a separate captured-emission credit, never folded back
# into the direct cost itself - see processes/process_emission.py). Without subtracting this,
# CCS-equipped units are charged CO2 cost on emissions that were captured and never released.
# Matches how the dashboard nets this (see dashboard/charts/bar/cost_bar_chart.py
# _include_process_direct_emission_cost: net = direct_emission_cost - saving_due_to_captured).
PROCESS_LEVEL_COST_CREDIT_TABLES = ('process_saving_due_to_captured_emission_in_euro',)

# Production-unit-level cost tables, split by whichever flow (energy carrier/product/
# by-product) they apply to. The purchase-cost tables here are net purchased-amount based
# (what the unit actually buys on the market), which correctly nets to ~0 for inputs a site
# produces internally - unlike the process-level gross consumption cost above. Downstream
# emission cost tables (per product/carrier/by-product) are deliberately excluded per the
# modeling decision this export follows; taxes, subsidies and sell-gain revenue are also
# excluded (this is a gross production cost figure, not a net cash-cost or margin).
PRODUCTION_UNIT_LEVEL_COST_TABLES = (
    'production_unit_energy_carrier_purchase_cost_in_euro',
    'production_unit_energy_carrier_upstream_emission_cost_in_euro',
    'production_unit_energy_carrier_renewably_bound_co2_emission_cost_in_euro',
    'production_unit_product_purchase_cost_in_euro',
    'production_unit_product_upstream_emission_cost_in_euro',
    'production_unit_product_renewably_bound_co2_emission_cost_in_euro',
    'production_unit_by_product_purchase_cost_in_euro',
    'production_unit_by_product_upstream_emission_cost_in_euro',
    'production_unit_by_product_renewably_bound_co2_emission_cost_in_euro',
)


@dataclass
class ProductionCostAttribution:
    """Average production cost for one product/region/year."""

    id_region: int
    id_product: int
    year: int
    cost_in_euro: float
    production_in_t: float


class SectorProductionCostAttributor:
    """
    Compute average production cost (EUR/t) per product, region and year.

    Only the given product ids are considered.

    Cost per production unit = process-level capex annuity + repair cost + opex + direct emission cost,
    plus production-unit-level net purchase cost + upstream emission cost + renewably-bound
    CO2 cost (energy carrier/product/by-product) plus CO2 transport and storage (the negative
    sell gain of the configured CO2 by-products) - excluding downstream emission cost, taxes,
    subsidies and all other sell-gain revenue.

    A production unit's total cost for a year is allocated across its products proportional to
    each product's share of that unit's output that year - the same production-weighted
    allocation used elsewhere in this project (see input/_apply_production_distribution.py) -
    since the underlying cost tables are not product-specific at production-unit granularity.
    Costs and production are then summed across production units within each (region, product,
    year) before dividing, so the result is a production-weighted average cost, not an average
    of per-unit averages.
    """

    def __init__(self, product_ids: list[int], transport_storage_by_product_ids: frozenset[int] = frozenset()):
        self._product_ids = product_ids
        self._transport_storage_by_product_ids = transport_storage_by_product_ids
        self._set_years(DEFAULT_YEARS)

    def _set_years(self, years: list[int]) -> None:
        self._years = list(years)
        self._year_columns = year_columns(self._years)

    def attribute_production_cost(
        self,
        database_path: Path,
        scenario_id: int,
    ) -> list[ProductionCostAttribution]:
        self._set_years(detect_years(database_path))
        production, cost_dfs, credit_dfs = self._read(database_path, scenario_id)

        production_by_pu_product = self._sum_by(production, ['id_region', 'id_production_unit', 'id_product'])

        total_cost_by_pu: dict[tuple[int, int], list[float]] = {}
        for df in cost_dfs:
            for key, year_values in self._sum_by(df, ['id_region', 'id_production_unit']).items():
                accumulated = total_cost_by_pu.setdefault(key, [0.0] * len(self._years))
                total_cost_by_pu[key] = [a + b for a, b in zip(accumulated, year_values, strict=False)]
        for df in credit_dfs:
            for key, year_values in self._sum_by(df, ['id_region', 'id_production_unit']).items():
                accumulated = total_cost_by_pu.setdefault(key, [0.0] * len(self._years))
                total_cost_by_pu[key] = [a - b for a, b in zip(accumulated, year_values, strict=False)]

        total_production_by_pu: dict[tuple[int, int], list[float]] = {}
        for (region, pu, _product), year_values in production_by_pu_product.items():
            key = (region, pu)
            accumulated = total_production_by_pu.setdefault(key, [0.0] * len(self._years))
            total_production_by_pu[key] = [a + b for a, b in zip(accumulated, year_values, strict=False)]

        region_product_cost: dict[tuple[int, int, int], float] = {}
        region_product_production: dict[tuple[int, int, int], float] = {}
        for (region, pu, product), prod_year_values in production_by_pu_product.items():
            pu_key = (region, pu)
            pu_total_cost = total_cost_by_pu.get(pu_key, [0.0] * len(self._years))
            pu_total_production = total_production_by_pu.get(pu_key, [0.0] * len(self._years))

            for i, year in enumerate(self._years):
                production_t = prod_year_values[i]
                pu_production_total = pu_total_production[i]
                if production_t <= 0 or pu_production_total <= 0:
                    continue

                allocated_cost = pu_total_cost[i] * (production_t / pu_production_total)

                key = (region, product, year)
                region_product_cost[key] = region_product_cost.get(key, 0.0) + allocated_cost
                region_product_production[key] = region_product_production.get(key, 0.0) + production_t

        return [
            ProductionCostAttribution(
                id_region=region,
                id_product=product,
                year=year,
                cost_in_euro=cost,
                production_in_t=region_product_production[(region, product, year)],
            )
            for (region, product, year), cost in region_product_cost.items()
        ]

    def _read(
        self,
        database_path: Path,
        scenario_id: int,
    ) -> tuple[pd.DataFrame, list[pd.DataFrame], list[pd.DataFrame]]:
        product_ids_sql = ', '.join(str(product_id) for product_id in self._product_ids)
        year_columns = ', '.join(self._year_columns)

        def _read_table(conn, table):
            return pd.read_sql_query(
                f"""
                SELECT id_region, id_production_unit, {year_columns}
                FROM {table}
                WHERE id_scenario = ?
                """,
                conn,
                params=(scenario_id,),
            )

        with closing(sqlite3.connect(database_path)) as conn, conn:
            production = pd.read_sql_query(
                f"""
                SELECT id_region, id_production_unit, id_product, {year_columns}
                FROM process_product_production_in_t
                WHERE id_scenario = ? AND id_product IN ({product_ids_sql})
                """,
                conn,
                params=(scenario_id,),
            )

            cost_dfs = [_read_table(conn, table) for table in (*PROCESS_LEVEL_COST_TABLES, *PRODUCTION_UNIT_LEVEL_COST_TABLES)]
            for table in OPTIONAL_PROCESS_LEVEL_COST_TABLES:
                optional_columns = optional_year_columns_sql(conn, table, self._year_columns)
                if optional_columns is not None:
                    cost_dfs.append(
                        pd.read_sql_query(
                            f'SELECT id_region, id_production_unit, {optional_columns} FROM {table} WHERE id_scenario = ?',
                            conn,
                            params=(scenario_id,),
                        )
                    )
            credit_dfs = [_read_table(conn, table) for table in PROCESS_LEVEL_COST_CREDIT_TABLES]
            if self._transport_storage_by_product_ids:
                # CO2 transport and storage is booked as a negative by-product sell gain; as a
                # credit (subtracted) a negative gain adds cost.
                ids_sql = ', '.join(str(i) for i in self._transport_storage_by_product_ids)
                credit_dfs.append(
                    pd.read_sql_query(
                        f"""
                    SELECT id_region, id_production_unit, {year_columns}
                    FROM production_unit_by_product_sell_gain_in_euro
                    WHERE id_scenario = ? AND id_by_product IN ({ids_sql})
                    """,
                        conn,
                        params=(scenario_id,),
                    )
                )

        return production, cost_dfs, credit_dfs

    def _sum_by(self, df: pd.DataFrame, keys: list[str]) -> dict[tuple[int, ...], list[float]]:
        if df.empty:
            return {}

        grouped = df.groupby(keys)[self._year_columns].sum()
        result: dict[tuple[int, ...], list[float]] = {}
        for index, row in grouped.iterrows():
            key = index if isinstance(index, tuple) else (index,)
            result[tuple(int(part) for part in key)] = [float(row[column]) for column in self._year_columns]
        return result
