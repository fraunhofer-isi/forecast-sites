# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

"""
Break the average production cost (EUR/t) down into its components.

The total is the one sector_production_cost_attributor.py reports; the breakdown is
by product and by technology, per region and year.

The components are exactly the cost tables the total is built from, so for every product/region/
year the components add up to the published "<product>|Production Cost":

    Capex                      process annuity on investment
    Repair                     process repair cost of plants running past their lifetime
                               (zero/absent for result files without process_repair_cost_in_euro)
    Opex                       process opex
    Fuel|<carrier>             net purchase cost of energy carriers (what the unit buys)
    Materials|<product>        net purchase cost of purchased products/by-products (ore, scrap, ...)
    CO2 cost|Direct            direct emission cost, net of the saving for captured emissions
    CO2 cost|Upstream incl. renewably bound
                               upstream and renewably-bound CO2 cost of everything the unit buys
    Memo|CO2 cost downstream   downstream emission cost; shown for information, NOT part of Total
                               (the existing production cost excludes it by design)
    CO2 transport and storage  the negative sell gain of the CO2 by-products (cost of captured CO2)

By product: each production unit's component is allocated to its products by output share - the
same rule the total uses - so the numbers reconcile exactly.

By technology: process-level components (capex, repair, opex, direct CO2) go to the technology of the
process that incurs them (a CCS add-on is split across the base routes co-located with it, like
investments). Components booked per production unit (fuel, materials, upstream CO2) are split
across the unit's technologies by output share; fuel by carrier uses the carrier's traced energy
use per technology instead when available. A production unit that runs several technologies at
once is rare (1-5 of ~180 units), so the output-share split only matters there.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pandas as pd

from result.iamc_mappings import CARRIER_LABELS
from result.sector_iamc.model_years import detect_years, optional_year_columns_sql, year_columns
from result.sector_iamc.sector_technology_attributor import ResultAttribution, SectorTechnologyAttributor

if TYPE_CHECKING:
    from pathlib import Path

    from result.sector_iamc.sector_config import SectorConfig

CAPEX = 'Capex'
REPAIR = 'Repair'
OPEX = 'Opex'
FUEL = 'Fuel'
MATERIALS = 'Materials'
CO2 = 'CO2 cost'
TRANSPORT_STORAGE = 'CO2 transport and storage'
# Downstream emission cost is deliberately not part of the production cost (modelling decision
# of the existing export); it is reported as a memo item next to it and excluded from Total.
MEMO_DOWNSTREAM = 'Memo|CO2 cost downstream'
MEMO_COMPONENTS = frozenset({MEMO_DOWNSTREAM})
TOTAL = 'Total'

# Sub-split of the CO2 cost: sub_kind 'co2', sub_id = one of these.
CO2_DIRECT, CO2_UPSTREAM = 0, 1
CO2_PART_LABELS = {CO2_DIRECT: 'Direct', CO2_UPSTREAM: 'Upstream incl. renewably bound'}

# (table, component, sign, co2 part) for process-level tables
PROCESS_LEVEL_TABLES = (
    ('process_annuity_on_investment_in_euro', CAPEX, 1.0, None),
    ('process_opex_in_euro', OPEX, 1.0, None),
    ('process_direct_emission_cost_in_euro', CO2, 1.0, CO2_DIRECT),
    ('process_saving_due_to_captured_emission_in_euro', CO2, -1.0, CO2_DIRECT),
)
# Same structure as PROCESS_LEVEL_TABLES, for tables that result files written by older model
# versions do not have; a missing table (or year column) contributes nothing.
OPTIONAL_PROCESS_LEVEL_TABLES = (('process_repair_cost_in_euro', REPAIR, 1.0, None),)
# (table, component, id column holding the sub-label or None, co2 part) for unit-level tables
UNIT_LEVEL_TABLES = (
    ('production_unit_energy_carrier_purchase_cost_in_euro', FUEL, 'id_energy_carrier', None),
    ('production_unit_energy_carrier_upstream_emission_cost_in_euro', CO2, None, CO2_UPSTREAM),
    ('production_unit_energy_carrier_renewably_bound_co2_emission_cost_in_euro', CO2, None, CO2_UPSTREAM),
    ('production_unit_product_purchase_cost_in_euro', MATERIALS, 'id_product', None),
    ('production_unit_product_upstream_emission_cost_in_euro', CO2, None, CO2_UPSTREAM),
    ('production_unit_product_renewably_bound_co2_emission_cost_in_euro', CO2, None, CO2_UPSTREAM),
    ('production_unit_by_product_purchase_cost_in_euro', MATERIALS, 'id_by_product', None),
    ('production_unit_by_product_upstream_emission_cost_in_euro', CO2, None, CO2_UPSTREAM),
    ('production_unit_by_product_renewably_bound_co2_emission_cost_in_euro', CO2, None, CO2_UPSTREAM),
    ('production_unit_energy_carrier_downstream_emission_cost_in_euro', MEMO_DOWNSTREAM, None, None),
    ('production_unit_product_downstream_emission_cost_in_euro', MEMO_DOWNSTREAM, None, None),
    ('production_unit_by_product_downstream_emission_cost_in_euro', MEMO_DOWNSTREAM, None, None),
)


@dataclass
class CostBreakdownRow:
    """Cost of one component for one product (and technology, if given), region and year."""

    id_region: int
    year: int
    id_product: int
    technology: str | None
    component: str  # e.g. 'Capex', 'Fuel', 'Fuel|Hard coal', 'Total'
    cost_in_euro: float
    production_in_t: float


class SectorProductionCostBreakdown:
    def __init__(self, config: SectorConfig):
        self._config = config
        self._attributor = SectorTechnologyAttributor(config)

    def breakdown(
        self,
        database_path: Path,
        scenario_id: int,
        final_energy: list[ResultAttribution] | None = None,
        technology_production: list[ResultAttribution] | None = None,
    ) -> tuple[list[CostBreakdownRow], list[CostBreakdownRow]]:
        """
        Return (by_product_rows, by_technology_rows).

        `final_energy` is the sector's traced
        final energy (SectorTechnologyAttributor.attribute_final_energy); pass it to avoid
        tracing twice, or leave None to trace here. `technology_production` replaces the
        per-process production as the by-technology output/denominator for sectors whose routes
        are attributed upstream (ammonia/methanol); the by-product split always uses the actual
        product output so it reconciles with the published production cost. Technologies are
        matched by their display label.
        """
        years = detect_years(database_path)
        self._years = years
        self._year_columns = year_columns(years)

        production, ccs_flags, active_counts = self._attributor.production_with_context(database_path, scenario_id)
        if final_energy is None:
            final_energy = self._attributor.attribute_final_energy(database_path, scenario_id)

        costs, names = self._read_costs(database_path, scenario_id)
        output_by_product = self._output_by_unit_technology(production)
        output_by_tech = (
            self._output_by_unit_technology(technology_production) if technology_production is not None else output_by_product
        )

        by_product = self._by_product(costs, output_by_product)
        by_technology = self._by_technology(costs, output_by_tech, ccs_flags, active_counts, final_energy)
        return (
            self._to_rows(by_product, output_by_product, names, by_technology=False),
            self._to_rows(by_technology, output_by_tech, names, by_technology=True),
        )

    # -- reading -----------------------------------------------------------------------------

    def _read_costs(self, database_path: Path, scenario_id: int) -> tuple[pd.DataFrame, dict[tuple[str, int], str]]:
        """
        Return all cost rows in long format.

        Columns: id_region, id_production_unit, id_process (or -1 for
        unit-level rows), component, sub_kind, sub_id (-1 if none), year, value.
        """
        columns = ', '.join(self._year_columns)
        frames = []
        with closing(sqlite3.connect(database_path)) as conn, conn:
            for table, select_columns, component, sign, co2_part in self._process_tables(conn, columns):
                df = pd.read_sql_query(
                    f'SELECT id_region, id_production_unit, id_process, {select_columns} FROM {table} WHERE id_scenario = ?',
                    conn,
                    params=(scenario_id,),
                )
                df[self._year_columns] = df[self._year_columns].astype(float).fillna(0.0) * sign
                df['component'] = component
                df['sub_kind'], df['sub_id'] = ('co2', co2_part) if co2_part is not None else ('', -1)
                frames.append(df)
            for table, component, id_column, co2_part in UNIT_LEVEL_TABLES:
                select_id = f', {id_column}' if id_column else ''
                df = pd.read_sql_query(
                    f'SELECT id_region, id_production_unit{select_id}, {columns} FROM {table} WHERE id_scenario = ?',
                    conn,
                    params=(scenario_id,),
                )
                df[self._year_columns] = df[self._year_columns].astype(float).fillna(0.0)
                df['id_process'] = -1
                if co2_part is not None:
                    df['sub_kind'], df['sub_id'] = 'co2', co2_part
                else:
                    df['sub_kind'] = {'id_energy_carrier': 'carrier', 'id_product': 'product', 'id_by_product': 'by_product'}.get(
                        id_column, ''
                    )
                    df['sub_id'] = df[id_column] if id_column else -1
                df['component'] = component
                frames.append(df.drop(columns=[id_column] if id_column else []))
            ids = self._config.co2_transport_storage_by_product_ids
            if ids:
                ids_sql = ', '.join(str(i) for i in ids)
                df = pd.read_sql_query(
                    f'SELECT id_region, id_production_unit, {columns} FROM production_unit_by_product_sell_gain_in_euro '
                    f'WHERE id_scenario = ? AND id_by_product IN ({ids_sql})',
                    conn,
                    params=(scenario_id,),
                )
                df[self._year_columns] = -df[self._year_columns].astype(float).fillna(0.0)  # negative sell gain = cost
                df['id_process'], df['component'], df['sub_kind'], df['sub_id'] = -1, TRANSPORT_STORAGE, '', -1
                frames.append(df)
            names = {}
            for kind, table in (('product', 'id_product'), ('by_product', 'id_by_product')):
                for row in conn.execute(f'SELECT id, name FROM {table}'):
                    names[(kind, int(row[0]))] = str(row[1])
        for carrier_id, label in CARRIER_LABELS.items():
            names[('carrier', carrier_id)] = label
        for part, label in CO2_PART_LABELS.items():
            names[('co2', part)] = label
        costs = pd.concat([frame for frame in frames if not frame.empty], ignore_index=True)
        costs = costs.melt(
            id_vars=['id_region', 'id_production_unit', 'id_process', 'component', 'sub_kind', 'sub_id'],
            value_vars=self._year_columns,
            var_name='year',
            value_name='value',
        )
        costs['year'] = costs['year'].str.lstrip('Y').astype(int)
        costs = costs[costs['value'] != 0]
        costs = costs.groupby(
            ['id_region', 'id_production_unit', 'id_process', 'component', 'sub_kind', 'sub_id', 'year'],
            as_index=False,
        )['value'].sum()
        return costs, names

    def _process_tables(self, conn: sqlite3.Connection, columns: str) -> list[tuple]:
        """(table, select columns, component, sign, co2 part) of every process-level table present in the database."""
        tables = [(table, columns, *rest) for table, *rest in PROCESS_LEVEL_TABLES]
        for table, *rest in OPTIONAL_PROCESS_LEVEL_TABLES:
            optional_columns = optional_year_columns_sql(conn, table, self._year_columns)
            if optional_columns is not None:
                tables.append((table, optional_columns, *rest))
        return tables

    def _output_by_unit_technology(self, production: list[ResultAttribution]) -> pd.DataFrame:
        return (
            pd.DataFrame(
                [
                    (
                        a.id_region,
                        a.id_production_unit,
                        a.year,
                        self._config.technology_label(a.technology.name),
                        a.technology.product_id,
                        a.value,
                    )
                    for a in production
                ],
                columns=['id_region', 'id_production_unit', 'year', 'technology', 'id_product', 'output_t'],
            )
            .groupby(['id_region', 'id_production_unit', 'year', 'technology', 'id_product'], as_index=False)['output_t']
            .sum()
        )

    # -- by product (same allocation as the published total) -----------------------------------

    @staticmethod
    def _by_product(costs: pd.DataFrame, output: pd.DataFrame) -> pd.DataFrame:
        unit_cost = costs.groupby(['id_region', 'id_production_unit', 'year', 'component', 'sub_kind', 'sub_id'], as_index=False)[
            'value'
        ].sum()
        by_product = output.groupby(['id_region', 'id_production_unit', 'year', 'id_product'], as_index=False)['output_t'].sum()
        unit_total = by_product.groupby(['id_region', 'id_production_unit', 'year'])['output_t'].transform('sum')
        by_product['share'] = by_product['output_t'] / unit_total
        merged = unit_cost.merge(by_product, on=['id_region', 'id_production_unit', 'year'])
        merged['cost'] = merged['value'] * merged['share']
        return merged[['id_region', 'id_product', 'year', 'component', 'sub_kind', 'sub_id', 'cost']]

    # -- by technology -------------------------------------------------------------------------

    def _by_technology(self, costs, output, ccs_flags, active_counts, final_energy) -> pd.DataFrame:
        output_weights = self._weights(output.assign(weight=output['output_t']))
        carrier_weights = self._carrier_weights(final_energy)

        allocated = []
        for row in costs.itertuples(index=False):
            unit_key = (row.id_region, row.id_production_unit, row.year)
            weights = self._technology_weights(row, unit_key, ccs_flags, active_counts, output_weights, carrier_weights)
            for (technology, product_id), share in weights.items():
                allocated.append(
                    (row.id_region, product_id, technology, row.year, row.component, row.sub_kind, row.sub_id, row.value * share)
                )
        return pd.DataFrame(
            allocated, columns=['id_region', 'id_product', 'technology', 'year', 'component', 'sub_kind', 'sub_id', 'cost']
        )

    def _technology_weights(self, row, unit_key, ccs_flags, active_counts, output_weights, carrier_weights):
        """
        {(technology, id_product): share} for one cost row; shares sum to 1 (or {} if the unit has no output).

        A row's own technology is used only if that technology produced output in the unit/year;
        otherwise (e.g. an idle blast furnace that still carries its annuity while the unit's output
        comes from another route) the cost is carried by the unit's producing technologies by output share.
        """
        region_id, unit_id, year = unit_key
        has_ccs = ccs_flags.get((unit_id, region_id, year), False)
        producing = output_weights.get(unit_key, {})

        own: dict[tuple[str, int], float] = {}
        if row.id_process >= 0:
            if row.id_process in self._config.ccs_process_ids:
                counts = active_counts.get((unit_id, region_id, year), {})
                total = sum(counts.values())
                own = (
                    {
                        (
                            self._config.technology_label(self._config.ccs_variant_of.get(base, base)),
                            self._product_id(base),
                        ): count / total
                        for base, count in counts.items()
                    }
                    if total > 0
                    else {}
                )
            else:
                technology = self._attributor.resolve_technology(int(row.id_process), has_ccs)
                if technology is not None:
                    own = {(self._config.technology_label(technology.name), technology.product_id): 1.0}
        elif row.sub_kind == 'carrier':
            own = carrier_weights.get((region_id, unit_id, year, int(row.sub_id)), {})

        if own and all(technology in producing for technology in own):
            return own
        return producing

    def _product_id(self, base_technology: str) -> int:
        return self._config.product_ids[self._config.technology_to_product_key[base_technology]]

    @staticmethod
    def _weights(df: pd.DataFrame) -> dict[tuple, dict[tuple[str, int], float]]:
        totals = df.groupby(['id_region', 'id_production_unit', 'year'])['weight'].transform('sum')
        df = df[totals > 0]
        weights: dict[tuple, dict[tuple[str, int], float]] = {}
        for row, total in zip(df.itertuples(index=False), totals[totals > 0], strict=False):
            weights.setdefault((row.id_region, row.id_production_unit, row.year), {})[(row.technology, row.id_product)] = (
                row.weight / total
            )
        return weights

    def _carrier_weights(self, final_energy: list[ResultAttribution]) -> dict[tuple, dict[tuple[str, int], float]]:
        """Share of each carrier's traced use per technology, per unit/year."""
        weights: dict[tuple, dict[tuple[str, int], float]] = {}
        totals: dict[tuple, float] = {}
        for a in final_energy:
            key = (a.id_region, a.id_production_unit, a.year, a.id_energy_carrier)
            tech_key = (self._config.technology_label(a.technology.name), a.technology.product_id)
            weights.setdefault(key, {})[tech_key] = weights.setdefault(key, {}).get(tech_key, 0.0) + a.value
            totals[key] = totals.get(key, 0.0) + a.value
        return {
            key: {tech: value / totals[key] for tech, value in techs.items()} for key, techs in weights.items() if totals[key] > 0
        }

    # -- to rows ------------------------------------------------------------------------------------

    @staticmethod
    def _to_rows(allocated: pd.DataFrame, output: pd.DataFrame, names, *, by_technology: bool) -> list[CostBreakdownRow]:
        keys = ['id_region', 'id_product', 'year'] + (['technology'] if by_technology else [])
        detail = allocated.groupby([*keys, 'component', 'sub_kind', 'sub_id'], as_index=False)['cost'].sum()
        detail['label'] = [
            row.component if row.sub_id < 0 else f'{row.component}|{names.get((row.sub_kind, int(row.sub_id)), row.sub_id)}'
            for row in detail.itertuples(index=False)
        ]
        component_totals = (
            detail.groupby([*keys, 'component'], as_index=False)['cost'].sum().rename(columns={'component': 'label'})
        )
        grand_total = (
            detail[~detail['component'].isin(MEMO_COMPONENTS)].groupby(keys, as_index=False)['cost'].sum().assign(label=TOTAL)
        )
        long = pd.concat([detail[[*keys, 'label', 'cost']], component_totals, grand_total], ignore_index=True)
        # Capex, Repair, Opex and CO2 cost have no sub-split, so their detail row equals their component total.
        long = long.drop_duplicates(subset=[*keys, 'label'])

        denominator = output.groupby(keys, as_index=False)['output_t'].sum()
        long = long.merge(denominator, on=keys)
        return [
            CostBreakdownRow(
                id_region=int(row.id_region),
                year=int(row.year),
                id_product=int(row.id_product),
                technology=str(row.technology) if by_technology else None,
                component=row.label,
                cost_in_euro=float(row.cost),
                production_in_t=float(row.output_t),
            )
            for row in long.itertuples(index=False)
            if row.output_t > 0
        ]
