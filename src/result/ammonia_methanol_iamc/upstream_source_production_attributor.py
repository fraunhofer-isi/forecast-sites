# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

"""
Attribute production to technology routes via the upstream precursor-carrier source.

This is for sectors where -- unlike steel -- the technology split happens one hop upstream of the actual
product-producing process rather than at the process itself.

Ammonia is the motivating case: every tonne of ammonia is produced by the same single process
(haber bosch) regardless of whether its hydrogen feedstock came from SMR, electrolysis, biomass
gasification, ATR, or a direct market purchase. SectorTechnologyAttributor.attribute_production
(sector_iamc/sector_technology_attributor.py) attributes by the product-producing process itself,
which is correct for steel (BF-BOF/DRI-H2-EAF/DRI-NG-EAF are genuinely separate processes) but
would label 100% of ammonia as "haber bosch" regardless of route. This attributor instead looks
at which process produced the precursor carrier (e.g. Hydrogen) consumed by the product-producing
process in each production unit/year, and splits that unit's product output proportionally to
each source's share of the precursor carrier supply. Any precursor carrier purchased directly
from the market (not produced on-site by one of the named route processes) is attributed to a
dedicated "imported" route.

This only requires per-production-unit accounting (not the full recursive chain-tracing that
UpstreamChainBuilder does for steel's final energy) because the ammonia/methanol precursor
carriers are purchasable commodities with a simple one-hop production-or-purchase balance per
production unit, and because ammonia's and methanol's processes never co-occur in the same
production unit in this database (verified against sub_production_unit.csv) -- so there is no
cross-product sharing of a single unit's purchased carrier amount to resolve.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from typing import TYPE_CHECKING

import pandas as pd

from result.sector_iamc.model_years import DEFAULT_YEARS, detect_years, year_columns
from result.sector_iamc.sector_config import Technology
from result.sector_iamc.sector_technology_attributor import ResultAttribution

if TYPE_CHECKING:
    from pathlib import Path

ZERO_SUPPLY_TOLERANCE = 1e-9


class UpstreamSourceProductionAttributor:
    def __init__(
        self,
        product_id: int,
        product_process_ids: list[int],
        route_processes: dict[str, list[int]],
        precursor_carrier_ids: list[int],
        imported_route_label: str,
        other_route_label: str = 'Other',
    ):
        self._product_id = product_id
        self._product_process_ids = product_process_ids
        self._route_processes = route_processes
        self._precursor_carrier_ids = precursor_carrier_ids
        self._imported_route_label = imported_route_label
        self._other_route_label = other_route_label
        self._set_years(DEFAULT_YEARS)

    def _set_years(self, years: list[int]) -> None:
        self._years = list(years)
        self._year_columns = year_columns(self._years)

    def attribute(self, database_path: Path, scenario_id: int) -> list[ResultAttribution]:
        self._set_years(detect_years(database_path))
        precursor_production, purchased, product_production = self._read(database_path, scenario_id)

        output_by_unit = self._sum_by(
            product_production[product_production['id_process'].isin(self._product_process_ids)],
            ['id_region', 'id_production_unit'],
        )

        supply_by_route_and_unit: dict[str, dict[tuple[int, int], list[float]]] = {}
        for route, process_ids in self._route_processes.items():
            sub = precursor_production[
                precursor_production['id_process'].isin(process_ids)
                & precursor_production['id_energy_carrier'].isin(self._precursor_carrier_ids)
            ]
            supply_by_route_and_unit[route] = self._sum_by(sub, ['id_region', 'id_production_unit'])

        imported_sub = purchased[purchased['id_energy_carrier'].isin(self._precursor_carrier_ids)]
        supply_by_route_and_unit[self._imported_route_label] = self._sum_by(imported_sub, ['id_region', 'id_production_unit'])

        attributed = []
        for (region_id, production_unit_id), output_year_values in output_by_unit.items():
            per_route_supply = {
                route: supply_by_unit.get((region_id, production_unit_id), [0.0] * len(self._years))
                for route, supply_by_unit in supply_by_route_and_unit.items()
            }
            total_supply = [sum(values[i] for values in per_route_supply.values()) for i in range(len(self._years))]

            for i, year in enumerate(self._years):
                output_t = output_year_values[i]
                if output_t == 0:
                    continue

                if total_supply[i] <= ZERO_SUPPLY_TOLERANCE:
                    attributed.append(self._attribution(region_id, production_unit_id, year, self._other_route_label, output_t))
                    continue

                remaining = output_t
                for route, values in per_route_supply.items():
                    share = values[i] / total_supply[i]
                    if share <= 0:
                        continue
                    value = output_t * share
                    remaining -= value
                    attributed.append(self._attribution(region_id, production_unit_id, year, route, value))

                if abs(remaining) > ZERO_SUPPLY_TOLERANCE:
                    attributed.append(self._attribution(region_id, production_unit_id, year, self._other_route_label, remaining))

        return attributed

    def _attribution(self, region_id: int, production_unit_id: int, year: int, route: str, value: float) -> ResultAttribution:
        return ResultAttribution(
            id_production_unit=production_unit_id,
            id_region=region_id,
            year=year,
            technology=Technology(name=route, product_id=self._product_id, has_ccs=False),
            id_energy_carrier=None,
            value=value,
        )

    def _read(self, database_path: Path, scenario_id: int) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
        year_columns = ', '.join(self._year_columns)
        with closing(sqlite3.connect(database_path)) as conn, conn:
            precursor_production = pd.read_sql_query(
                f"""
                SELECT id_region, id_production_unit, id_process, id_energy_carrier, {year_columns}
                FROM process_energy_carrier_production_in_gj
                WHERE id_scenario = ?
                """,
                conn,
                params=(scenario_id,),
            )
            purchased = pd.read_sql_query(
                f"""
                SELECT id_region, id_production_unit, id_energy_carrier, {year_columns}
                FROM production_unit_energy_carrier_purchased_amount_in_gj
                WHERE id_scenario = ?
                """,
                conn,
                params=(scenario_id,),
            )
            product_production = pd.read_sql_query(
                f"""
                SELECT id_region, id_production_unit, id_process, id_product, {year_columns}
                FROM process_product_production_in_t
                WHERE id_scenario = ? AND id_product = ?
                """,
                conn,
                params=(scenario_id, self._product_id),
            )
        return precursor_production, purchased, product_production

    def _sum_by(self, df: pd.DataFrame, keys: list[str]) -> dict[tuple[int, ...], list[float]]:
        if df.empty:
            return {}

        grouped = df.groupby(keys)[self._year_columns].sum()
        result: dict[tuple[int, ...], list[float]] = {}
        for index, row in grouped.iterrows():
            key = index if isinstance(index, tuple) else (index,)
            result[tuple(int(part) for part in key)] = [float(row[column]) for column in self._year_columns]
        return result
