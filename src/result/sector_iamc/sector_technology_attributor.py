# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

"""
Attribute result data to a sector's technologies, based on process execution counts.

Generic counterpart of what used to be steel-only logic in steel_technology_attributor.py --
see that module's (now-removed) history for the original, steel-specific version this was
generalized from; the algorithm and its correctness notes are unchanged, only the hardcoded
process-id/technology mapping became config-driven.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import pandas as pd

from result.iamc_mappings import CO2_BY_PRODUCT_IDS, LINK_BY_PRODUCT_IDS, NON_ENERGY_CARRIER_IDS
from result.sector_iamc.model_years import DEFAULT_YEARS, detect_years, year_columns
from result.sector_iamc.sector_config import SectorConfig, Technology
from route_analysis.upstream_chain_builder import UpstreamChainBuilder

if TYPE_CHECKING:
    from pathlib import Path


# Sold amounts below this are numerical noise of the LP solution, not a co-product.
MIN_SOLD_GJ = 1.0


@dataclass
class ResultAttribution:
    """Single attributed result row."""

    id_production_unit: int
    id_region: int
    year: int
    technology: Technology
    id_energy_carrier: int | None
    value: float
    # Final energy only: the amount stems from feedstock demands (non-energy use), not from energy demands.
    non_energy: bool = False


class SectorTechnologyAttributor:
    """Attribute result data (final energy, production, investments) to a sector's technologies."""

    def __init__(self, config: SectorConfig):
        self._config = config
        self._split_shares: dict[tuple[int, int, int, int], dict[str, float]] = {}
        self._set_years(DEFAULT_YEARS)

    def _set_years(self, years: list[int]) -> None:
        self._years = list(years)
        self._year_columns = year_columns(self._years)

    def _detect_years(self, database_path: Path) -> None:
        """Use the model years actually present in the output database (e.g. 2020-2025)."""
        self._set_years(detect_years(database_path))

    # -- final energy --------------------------------------------------------------------

    def attribute_final_energy(self, database_path: Path, scenario_id: int) -> list[ResultAttribution]:
        """
        Attribute net purchased energy to technologies using upstream chain tracing.

        Uses UpstreamChainBuilder to trace energy flows from each of the sector's products back
        to purchased energy carriers. This correctly handles mixed production units where
        multiple technologies exist.
        """
        self._detect_years(database_path)
        context, region_ids, lhv_map, exec_counts = self._read_upstream_chain_data(database_path, scenario_id)
        exec_counts = self._keep_sector_units(exec_counts, database_path)
        self._prepare_split_shares(database_path, scenario_id, exec_counts)
        if not context or not region_ids:
            return []

        ccs_flags = self._build_ccs_flags(exec_counts)
        production_units_by_region = self._production_units_by_region(exec_counts)

        attributed = []
        product_ids = list(self._config.product_ids.values())

        # Process each region/production-unit/year. Tracing per production unit (rather than
        # pooling the whole region) is required to resolve CCS the same way as production/
        # investment: co-location data only exists at production-unit granularity, so a
        # region-wide trace can't tell which specific unit's fuel use should be tagged -CCS.
        for region_id in region_ids:
            for pu_id in production_units_by_region.get(region_id, []):
                for year in self._years:
                    key = (pu_id, region_id, year)
                    has_ccs = ccs_flags.get(key, False)

                    # One chain for all of the sector's products: a process supplying several of
                    # them (a steam cracker makes olefins and aromatics) is counted once per output
                    # share, so the flows of the chain simply add up.
                    chain = self._trace_upstream(context, year, lhv_map, product_ids, region_id, pu_id)
                    merged_flows = self._merge_purchased_flows(chain)
                    feedstock_flows = self._merge_purchased_flows(chain, feedstock=True)
                    for (carrier_id, _process_id, route_process_id), amount_gj in merged_flows.items():
                        feedstock_gj = min(feedstock_flows.get((carrier_id, _process_id, route_process_id), 0.0), amount_gj)
                        for technology, share in self._technology_shares(route_process_id, pu_id, region_id, year, has_ccs):
                            for non_energy, part_gj in ((False, amount_gj - feedstock_gj), (True, feedstock_gj)):
                                if part_gj <= 0:
                                    continue
                                attributed.append(
                                    ResultAttribution(
                                        id_production_unit=pu_id,
                                        id_region=region_id,
                                        year=year,
                                        technology=technology,
                                        id_energy_carrier=carrier_id,
                                        value=part_gj * share,
                                        non_energy=non_energy,
                                    )
                                )

        return attributed

    def _merge_purchased_flows(self, chain, *, feedstock: bool = False) -> dict[tuple[int, int, int], float]:
        """
        Sum the purchased carrier flows of a chain to {(carrier, purchasing process, route process): GJ}.

        With feedstock=True only the part stemming from feedstock demands (non-energy use) of the purchasing
        process; the rest is energy use. A purchase is labelled by the process that first consumes it.

        A purchase by a process outside the technology taxonomy (e.g. a heat module that burns the
        fuel for a kiln, or a cracker furnace serving its feedstock modules) belongs to the route
        process(es) it serves: it is split over them along the chain (see _route_process_shares).
        A chain can reach the same purchase more than once (e.g. a gasifier whose hydrogen co-output
        is burnt for the steam the gasifier itself needs); each reach is a separate share and adds up.
        """
        consumers = self._consumers_by_producer(chain)
        merged_flows: dict[tuple[int, int, int], float] = {}
        flows = chain.purchased_feedstock_flows if feedstock else chain.purchased_carrier_flows
        for carrier_id, process_id, amount_gj in flows:
            if carrier_id in self._config.internal_carrier_ids or process_id not in chain.process_ids:
                continue
            if feedstock and (process_id, carrier_id) in self._config.feedstock_as_energy:
                continue
            for route_process_id, share in self._route_process_shares(process_id, consumers).items():
                flow_key = (carrier_id, process_id, route_process_id)
                merged_flows[flow_key] = merged_flows.get(flow_key, 0.0) + amount_gj * share
        return merged_flows

    @staticmethod
    def _consumers_by_producer(chain) -> dict[int, dict[int, float]]:
        """Map each producing process to {consuming process: amount} over the carrier, product and by-product flows of a chain."""
        consumers: dict[int, dict[int, float]] = {}
        for flows in (chain.carrier_flows, chain.product_flows, chain.by_product_flows):
            for producing_process_id, _output_id, consuming_process_id, amount in flows:
                if producing_process_id == consuming_process_id:
                    continue
                by_consumer = consumers.setdefault(producing_process_id, {})
                by_consumer[consuming_process_id] = by_consumer.get(consuming_process_id, 0.0) + amount
        # A capacity process serves the feedstock modules whose link by-product it consumes.
        for capacity_process_id, _link_id, module_process_id, amount in chain.link_flows:
            by_module = consumers.setdefault(capacity_process_id, {})
            by_module[module_process_id] = by_module.get(module_process_id, 0.0) + amount
        return consumers

    def _route_process_shares(self, process_id: int, consumers: dict[int, dict[int, float]]) -> dict[int, float]:
        """
        Return {route process: share} that a purchase of `process_id` is attributed to.

        A route process (one in process_to_technology) keeps its own purchases. Any other process
        passes them on to the processes consuming its output, in proportion to the amounts they
        take, until a route process is reached. Purchases that reach no route process are dropped.
        The amounts of one producer are added as they are, so a producer passing on both a carrier
        (GJ) and a product (t) to different consumers is split by mixed units; no such process is
        known in the current databases.
        """
        if process_id in self._config.process_to_technology:
            return {process_id: 1.0}

        shares: dict[int, float] = {}
        stack = [(process_id, 1.0, frozenset({process_id}))]
        while stack:
            current, share, visited = stack.pop()
            by_consumer = consumers.get(current, {})
            total = sum(by_consumer.values())
            if total <= 0:
                continue
            for consumer, amount in by_consumer.items():
                consumer_share = share * amount / total
                if consumer in self._config.process_to_technology:
                    shares[consumer] = shares.get(consumer, 0.0) + consumer_share
                elif consumer not in visited:
                    stack.append((consumer, consumer_share, visited | {consumer}))
        return shares

    def _production_units_by_region(self, exec_counts: pd.DataFrame) -> dict[int, list[int]]:
        """
        Return the distinct (region -> production units) that run one of this sector's base processes.

        This scopes the per-production-unit final-energy trace instead of tracing every
        production unit in the multi-sector model.
        """
        sector_rows = exec_counts[~exec_counts['id_process'].isin(self._config.ccs_process_ids)]
        sector_rows = sector_rows[sector_rows['id_process'].isin(self._config.process_to_technology)]

        by_region: dict[int, list[int]] = {}
        for region_id, pu_id in sector_rows[['id_region', 'id_production_unit']].drop_duplicates().itertuples(index=False):
            by_region.setdefault(int(region_id), []).append(int(pu_id))
        return by_region

    def _read_upstream_chain_data(self, database_path: Path, scenario_id: int) -> tuple[dict, list[int], dict, pd.DataFrame]:
        """Read data required for upstream chain analysis."""
        with closing(sqlite3.connect(database_path)) as conn, conn:
            region_ids = pd.read_sql_query(
                'SELECT DISTINCT id_region FROM process_execution_count WHERE id_scenario = ?',
                conn,
                params=(scenario_id,),
            )['id_region'].tolist()

            # id_production_unit is included everywhere it exists so the trace can be scoped
            # per production unit (needed to resolve CCS consistently with the production/
            # investment tables - CCS co-location and dominant-route data only exist at
            # production-unit granularity). These are generic result tables shared by every
            # sector in the multi-sector database, not specific to this SectorConfig.
            tables_with_id_columns = {
                'process_product_production_in_t': 'id_process, id_product',
                'process_energy_carrier_energy_demand_in_gj': 'id_process, id_energy_carrier',
                'process_energy_carrier_feedstock_demand_in_gj': 'id_process, id_energy_carrier',
                'process_energy_carrier_production_in_gj': 'id_process, id_energy_carrier',
                'process_product_feedstock_demand_in_t': 'id_process, id_product',
                'process_by_product_production_in_t': 'id_process, id_by_product',
                'process_by_product_feedstock_demand_in_t': 'id_process, id_by_product',
                'production_unit_energy_carrier_purchased_amount_in_gj': 'id_energy_carrier',
            }
            context = {}
            for table, id_columns in tables_with_id_columns.items():
                context[table] = pd.read_sql_query(
                    f'SELECT {id_columns}, id_region, id_production_unit, '
                    f'{", ".join(self._year_columns)} FROM {table} WHERE id_scenario = ?',
                    conn,
                    params=(scenario_id,),
                )

            exec_counts = pd.read_sql_query(
                'SELECT id_scenario, id_region, id_production_unit, id_process, '
                f'{", ".join(self._year_columns)} FROM process_execution_count WHERE id_scenario = ?',
                conn,
                params=(scenario_id,),
            )

            lhv_df = pd.read_sql_query(
                'SELECT id_energy_carrier, lower_heating_value_in_gj_per_t FROM energy_carrier_lower_heating_value_in_gj_per_t',
                conn,
            )
            lhv_map = dict(zip(lhv_df['id_energy_carrier'], lhv_df['lower_heating_value_in_gj_per_t'], strict=False))

        # Deliberately NOT filtered to this sector's own product ids here: the upstream tracer
        # needs the full production table (including intermediate products, e.g. steel's pig
        # iron/sponge iron) to walk back from the final product through the chain to where most
        # of the real fuel use happens. Filtering to only the final products early makes every
        # route's chain stop one step too soon, misclassifying an intermediate product as a
        # "purchased product" instead of tracing into its producer.
        return context, region_ids, lhv_map, exec_counts

    def _trace_upstream(
        self,
        context: dict,
        year: int,
        lhv_map: dict,
        product_ids: list[int],
        region_id: int,
        production_unit_id: int,
    ):
        """
        Trace the upstream chain for one product in one production unit/region.

        Scoping to a single production unit (not just the region) is required so CCS
        co-location, which is only recorded at production-unit granularity, can be resolved
        consistently with the production/investment tables - a region-wide trace pools every
        unit's carrier flows together and can't tell which unit's fuel use should be tagged -CCS.
        """
        pu_context = {}
        for key, df in context.items():
            if df is None or df.empty:
                pu_context[key] = df
                continue
            mask = pd.Series(data=True, index=df.index)
            if 'id_region' in df.columns:
                mask &= df['id_region'] == region_id
            if 'id_production_unit' in df.columns:
                mask &= df['id_production_unit'] == production_unit_id
            pu_context[key] = df[mask].copy()

        builder = UpstreamChainBuilder(pu_context, year, lhv_map, NON_ENERGY_CARRIER_IDS, LINK_BY_PRODUCT_IDS, CO2_BY_PRODUCT_IDS)
        return builder.trace_upstream(product_ids)

    # -- technology resolution ------------------------------------------------------------

    def _resolve_technology(self, process_id: int, has_ccs: bool) -> Technology | None:
        """
        Map a process ID to a Technology, upgrading to its +CCS variant when CCS is co-located.

        Co-located means: in the same production unit/year.

        A generic capture/add-on process (ccs_process_ids) can pair with any base pathway, so
        it is resolved per production-unit/year rather than per-process. This is a co-location
        rule, not an ownership rule: every base route active alongside it in that unit/year gets
        the CCS-tagged technology (production/final-energy are physical quantities per route, so
        there's no double-counting risk the way there would be for a euro investment amount -
        see _build_active_base_technology_counts for how the add-on's own investment, which
        genuinely is a single euro amount, is instead split across every co-located route).
        """
        base_name = self._config.process_to_technology.get(process_id)
        if base_name is None:
            return None

        product_key = self._config.technology_to_product_key.get(base_name)
        if product_key is None:
            return None
        product_id = self._config.product_ids[product_key]

        if has_ccs and base_name in self._config.ccs_variant_of:
            return Technology(name=self._config.ccs_variant_of[base_name], product_id=product_id, has_ccs=True)
        return Technology(name=base_name, product_id=product_id, has_ccs=False)

    def _build_active_base_technology_counts(self, exec_counts: pd.DataFrame) -> dict[tuple[int, int, int], dict[str, float]]:
        """
        Find every base technology active per production-unit/year, weighted by execution count.

        Used to split a CCS add-on's investment across co-located base routes
        proportional to each route's share of execution count there (see _attribute_by_process),
        rather than crediting one route or duplicating the full amount onto each.
        """
        active: dict[tuple[int, int, int], dict[str, float]] = {}
        for _, row in exec_counts.iterrows():
            process_id = int(row['id_process'])
            if process_id in self._config.ccs_process_ids:
                continue
            base_name = self._config.process_to_technology.get(process_id)
            if base_name is None:
                continue
            pu_id = int(row['id_production_unit'])
            region_id = int(row['id_region'])
            for year_col, year in zip(self._year_columns, self._years, strict=False):
                count = row[year_col]
                if pd.isna(count) or count <= 0:
                    continue
                key = (pu_id, region_id, year)
                technology_counts = active.setdefault(key, {})
                technology_counts[base_name] = technology_counts.get(base_name, 0.0) + float(count)
        return active

    def _build_ccs_flags(self, exec_counts: pd.DataFrame) -> dict[tuple[int, int, int], bool]:
        """
        Determine whether any add-on (CCS) process is active for each production-unit/year.

        Always empty for sectors with no ccs_process_ids configured -- the correct no-op.
        """
        if not self._config.ccs_process_ids:
            return {}

        ccs_flags: dict[tuple[int, int, int], bool] = {}
        for _, row in exec_counts.iterrows():
            process_id = int(row['id_process'])
            if process_id not in self._config.ccs_process_ids:
                continue
            pu_id = int(row['id_production_unit'])
            region_id = int(row['id_region'])
            for year_col, year in zip(self._year_columns, self._years, strict=False):
                count = row[year_col]
                if pd.isna(count) or count <= 0:
                    continue
                ccs_flags[(pu_id, region_id, year)] = True
        return ccs_flags

    # -- production -------------------------------------------------------------------------

    def attribute_production(self, database_path: Path, scenario_id: int) -> list[ResultAttribution]:
        """Attribute production to technologies."""
        self._detect_years(database_path)
        production, exec_counts = self._read_production_and_exec_counts(database_path, scenario_id)
        production = self._keep_sector_units(production, database_path)
        ccs_flags = self._build_ccs_flags(exec_counts)
        self._prepare_split_shares(database_path, scenario_id, exec_counts)
        return self._attribute_by_product(production, ccs_flags)

    def production_with_context(
        self, database_path: Path, scenario_id: int
    ) -> tuple[list[ResultAttribution], dict[tuple[int, int, int], bool], dict[tuple[int, int, int], dict[str, float]]]:
        """
        Return production by technology plus what is needed to attribute other results the same way.

        That is: the CCS co-location flags and the active base technologies per production
        unit/year (both keyed by (production_unit, region, year)).
        """
        self._detect_years(database_path)
        production, exec_counts = self._read_production_and_exec_counts(database_path, scenario_id)
        production = self._keep_sector_units(production, database_path)
        ccs_flags = self._build_ccs_flags(exec_counts)
        self._prepare_split_shares(database_path, scenario_id, exec_counts)
        attributed = self._attribute_by_product(production, ccs_flags)
        return attributed, ccs_flags, self._build_active_base_technology_counts(exec_counts)

    def resolve_technology(self, process_id: int, has_ccs: bool) -> Technology | None:
        return self._resolve_technology(process_id, has_ccs)

    def _read_production_and_exec_counts(self, database_path: Path, scenario_id: int) -> tuple[pd.DataFrame, pd.DataFrame]:
        product_ids_sql = ', '.join(str(p) for p in self._config.product_ids.values())
        with closing(sqlite3.connect(database_path)) as conn, conn:
            production = pd.read_sql_query(
                f"""
                SELECT id_scenario, id_region, id_production_unit, id_process, id_product,
                       {', '.join(self._year_columns)}
                FROM process_product_production_in_t
                WHERE id_scenario = ? AND id_product IN ({product_ids_sql})
                """,
                conn,
                params=(scenario_id,),
            )
            exec_counts = pd.read_sql_query(
                f"""
                SELECT id_scenario, id_region, id_production_unit, id_process,
                       {', '.join(self._year_columns)}
                FROM process_execution_count
                WHERE id_scenario = ?
                """,
                conn,
                params=(scenario_id,),
            )
        return production, exec_counts

    def _attribute_by_product(
        self,
        data: pd.DataFrame,
        ccs_flags: dict[tuple[int, int, int], bool],
    ) -> list[ResultAttribution]:
        """
        Attribute production data to technologies, per the specific process that produced it.

        Classifying per-process (rather than picking one dominant technology per production
        unit) is required because a single production unit can run multiple technologies side
        by side during a transition (e.g. residual old route alongside new capacity) -
        collapsing them to one label would hide the new route's output entirely.
        """
        attributed = []
        for _, row in data.iterrows():
            pu_id = int(row['id_production_unit'])
            region_id = int(row['id_region'])
            process_id = int(row['id_process'])

            for year_col, year in zip(self._year_columns, self._years, strict=False):
                value = row[year_col]
                if pd.isna(value) or value == 0:
                    continue

                has_ccs = ccs_flags.get((pu_id, region_id, year), False)
                # The output counts for the product actually made: a route can make several
                # products (a steam cracker makes olefins and aromatics).
                product_id = int(row['id_product'])
                for technology, share in self._technology_shares(process_id, pu_id, region_id, year, has_ccs):
                    attributed.append(
                        ResultAttribution(
                            id_production_unit=pu_id,
                            id_region=region_id,
                            year=year,
                            technology=replace(technology, product_id=product_id),
                            id_energy_carrier=None,
                            value=float(value) * share,
                        )
                    )

        return attributed

    def _technology_of_base(self, base_name: str, has_ccs: bool) -> Technology:
        product_id = self._config.product_ids[self._config.technology_to_product_key[base_name]]
        if has_ccs and base_name in self._config.ccs_variant_of:
            return Technology(name=self._config.ccs_variant_of[base_name], product_id=product_id, has_ccs=True)
        return Technology(name=base_name, product_id=product_id, has_ccs=False)

    def _technology_shares(
        self, process_id: int, pu_id: int, region_id: int, year: int, has_ccs: bool
    ) -> list[tuple[Technology, float]]:
        """
        Return the technologies a process's result in one production unit/year belongs to, with their shares.

        A split process (shared_output_split, carrier_source_split) is spread over several base
        technologies; any other process belongs to its own technology. Empty if it has none.
        """
        shares = self._split_shares.get((process_id, pu_id, region_id, year))
        if shares:
            return [(self._technology_of_base(name, has_ccs), share) for name, share in shares.items()]
        technology = self._resolve_technology(process_id, has_ccs)
        return [] if technology is None else [(technology, 1.0)]

    def _prepare_split_shares(self, database_path: Path, scenario_id: int, exec_counts: pd.DataFrame) -> None:
        """Compute the shares of every split process per production unit/year (see _technology_shares)."""
        self._split_shares = self._build_split_shares(exec_counts)
        self._split_shares.update(self._build_carrier_source_shares(database_path, scenario_id))
        self._split_shares.update(self._build_link_shares(database_path, scenario_id))

    def _build_link_shares(self, database_path: Path, scenario_id: int) -> dict[tuple[int, int, int, int], dict[str, float]]:
        """
        Compute the shares of the capacity processes from the feedstock modules producing their link by-products.

        Keyed (capacity process, production unit, region, year), e.g. a steam cracker furnace by the
        naphtha modules it serves. A module that is itself split passes on its shares (MtO by methanol
        source). Used for results booked on the capacity process itself, e.g. its investment.
        """
        links_sql = ', '.join(str(int(link)) for link in sorted(LINK_BY_PRODUCT_IDS))
        columns = ', '.join(self._year_columns)
        with closing(sqlite3.connect(database_path)) as conn, conn:
            try:
                produced = pd.read_sql_query(
                    f'SELECT id_region, id_production_unit, id_process, id_by_product, {columns} '
                    f'FROM process_by_product_production_in_t WHERE id_scenario = ? AND id_by_product IN ({links_sql})',
                    conn,
                    params=(scenario_id,),
                )
                consumed = pd.read_sql_query(
                    f'SELECT DISTINCT id_region, id_production_unit, id_process, id_by_product '
                    f'FROM process_by_product_feedstock_demand_in_t WHERE id_scenario = ? AND id_by_product IN ({links_sql})',
                    conn,
                    params=(scenario_id,),
                )
            except (sqlite3.OperationalError, pd.errors.DatabaseError):
                return {}
        shares: dict[tuple[int, int, int, int], dict[str, float]] = {}
        long_df = produced.melt(
            id_vars=['id_region', 'id_production_unit', 'id_process', 'id_by_product'],
            value_vars=self._year_columns,
            var_name='column',
            value_name='t',
        )
        long_df = long_df[long_df['t'] > 0]
        year_of = dict(zip(self._year_columns, self._years, strict=True))
        for capacity in consumed.itertuples(index=False):
            modules = long_df[
                (long_df['id_production_unit'] == capacity.id_production_unit)
                & (long_df['id_region'] == capacity.id_region)
                & (long_df['id_by_product'] == capacity.id_by_product)
            ]
            for column, by_year in modules.groupby('column'):
                year = year_of[column]
                by_name: dict[str, float] = {}
                for module in by_year.itertuples(index=False):
                    names = self._split_shares.get(
                        (int(module.id_process), int(capacity.id_production_unit), int(capacity.id_region), year)
                    )
                    if not names:
                        name = self._config.process_to_technology.get(int(module.id_process))
                        names = {name: 1.0} if name else {}
                    for name, share in names.items():
                        by_name[name] = by_name.get(name, 0.0) + float(module.t) * share
                total = sum(by_name.values())
                if total > 0:
                    key = (int(capacity.id_process), int(capacity.id_production_unit), int(capacity.id_region), year)
                    shares[key] = {name: value / total for name, value in by_name.items()}
        return shares

    def _build_carrier_source_shares(
        self, database_path: Path, scenario_id: int
    ) -> dict[tuple[int, int, int, int], dict[str, float]]:
        """
        Compute the shares of the processes in config.carrier_source_split from the suppliers of their carriers.

        Keyed (process, production unit, region, year). A supplier that is itself a split process passes
        on its own shares (e.g. MtO by its methanol sources); a supplier without technology counts for the
        split process's fallback technology.
        """
        if not self._config.carrier_source_split:
            return {}
        supply = self._read_carrier_supply(database_path, scenario_id)
        units = {(pu_id, region_id, year) for pu_id, region_id, year, _ in supply}
        shares = {}
        for process_id in self._config.carrier_source_split:
            for unit in units:
                process_shares = self._carrier_source_shares(process_id, unit, supply, frozenset({process_id}))
                if process_shares:
                    shares[(process_id, *unit)] = process_shares
        return shares

    def _carrier_source_shares(
        self,
        process_id: int,
        unit: tuple[int, int, int],
        supply: dict[tuple[int, int, int, int], dict[tuple[str, int], float]],
        visiting: frozenset[int],
    ) -> dict[str, float]:
        """Return {base technology: share} of one split process in one (production unit, region, year)."""
        splits = self._config.carrier_source_split
        split = splits[process_id]
        fallback = self._config.process_to_technology[process_id]
        by_name: dict[str, float] = {}
        for carrier in split.carrier_ids:
            for (kind, supplier), amount in supply.get((*unit, carrier), {}).items():
                if kind == 'purchase':
                    names = {split.purchased_technology.get(supplier, fallback): 1.0}
                elif supplier in splits and supplier not in visiting:
                    own_fallback = {self._config.process_to_technology.get(supplier, fallback): 1.0}
                    names = self._carrier_source_shares(supplier, unit, supply, visiting | {supplier}) or own_fallback
                else:
                    names = {self._config.process_to_technology.get(supplier, fallback): 1.0}
                for name, share in names.items():
                    by_name[name] = by_name.get(name, 0.0) + amount * share
        total = sum(by_name.values())
        return {name: value / total for name, value in by_name.items()} if total > 0 else {}

    def _read_carrier_supply(
        self, database_path: Path, scenario_id: int
    ) -> dict[tuple[int, int, int, int], dict[tuple[str, int], float]]:
        """
        Return the supply of the split carriers per (production unit, region, year, carrier).

        Values are {('process', id_process) or ('purchase', id_energy_carrier): GJ}.
        """
        carrier_ids = {carrier for split in self._config.carrier_source_split.values() for carrier in split.carrier_ids}
        carriers_sql = ', '.join(str(int(carrier)) for carrier in sorted(carrier_ids))
        columns = ', '.join(self._year_columns)
        queries = {
            'process': (
                f'SELECT id_region, id_production_unit, id_process AS supplier, id_energy_carrier, {columns} '
                'FROM process_energy_carrier_production_in_gj '
                f'WHERE id_scenario = ? AND id_energy_carrier IN ({carriers_sql})'
            ),
            'purchase': (
                f'SELECT id_region, id_production_unit, id_energy_carrier AS supplier, id_energy_carrier, {columns} '
                'FROM production_unit_energy_carrier_purchased_amount_in_gj '
                f'WHERE id_scenario = ? AND id_energy_carrier IN ({carriers_sql})'
            ),
        }
        supply: dict[tuple[int, int, int, int], dict[tuple[str, int], float]] = {}
        with closing(sqlite3.connect(database_path)) as conn, conn:
            for kind, query in queries.items():
                frame = pd.read_sql_query(query, conn, params=(scenario_id,))
                long_df = frame.melt(
                    id_vars=['id_region', 'id_production_unit', 'supplier', 'id_energy_carrier'],
                    value_vars=self._year_columns,
                    var_name='column',
                    value_name='gj',
                )
                long_df = long_df[long_df['gj'] > 0]
                year_of = dict(zip(self._year_columns, self._years, strict=True))
                for row in long_df.itertuples(index=False):
                    key = (int(row.id_production_unit), int(row.id_region), year_of[row.column], int(row.id_energy_carrier))
                    by_supplier = supply.setdefault(key, {})
                    by_supplier[(kind, int(row.supplier))] = by_supplier.get((kind, int(row.supplier)), 0.0) + float(row.gj)
        return supply

    def _build_split_shares(self, exec_counts: pd.DataFrame) -> dict[tuple[int, int, int, int], dict[str, float]]:
        """
        Compute the output share per base technology for each process in config.shared_output_split.

        Shares are per production unit/year, from the switch processes' execution counts.
        Keyed (producing process, production unit, region, year). Absent where no switch process
        ran, so the producing process's own technology label applies.
        """
        shares: dict[tuple[int, int, int, int], dict[str, float]] = {}
        for producing_process, switches in self._config.shared_output_split.items():
            rows = exec_counts[exec_counts['id_process'].isin(switches)]
            totals: dict[tuple[int, int, int], dict[str, float]] = {}
            for row in rows.itertuples(index=False):
                name = switches[int(row.id_process)]
                for year_col, year in zip(self._year_columns, self._years, strict=False):
                    count = getattr(row, year_col)
                    if pd.isna(count) or count <= 0:
                        continue
                    key = (int(row.id_production_unit), int(row.id_region), year)
                    by_name = totals.setdefault(key, {})
                    by_name[name] = by_name.get(name, 0.0) + float(count)
            for (pu_id, region_id, year), by_name in totals.items():
                total = sum(by_name.values())
                shares[(producing_process, pu_id, region_id, year)] = {name: count / total for name, count in by_name.items()}
        return shares

    # -- investments --------------------------------------------------------------------

    def attribute_sold_carriers(self, database_path: Path, scenario_id: int) -> list[ResultAttribution]:
        """
        Attribute the energy carriers a production unit sells (exports) to the technologies that produce them.

        The fuel behind a sold co-product (e.g. blast furnace gas sold to a power plant) is not part
        of the final energy of the routes; the co-product is reported here instead. The export of a
        carrier is split over the processes producing it in that unit/year by their production.
        Exports of processes outside the technology taxonomy and of internal or non-energy carriers
        are not reported.
        """
        self._detect_years(database_path)
        with closing(sqlite3.connect(database_path)) as conn, conn:
            columns = ', '.join(self._year_columns)
            exports = pd.read_sql_query(
                f'SELECT id_region, id_production_unit, id_energy_carrier, {columns} '
                'FROM production_unit_energy_carrier_export_in_gj WHERE id_scenario = ?',
                conn,
                params=(scenario_id,),
            )
            production = pd.read_sql_query(
                f'SELECT id_region, id_production_unit, id_process, id_energy_carrier, {columns} '
                'FROM process_energy_carrier_production_in_gj WHERE id_scenario = ?',
                conn,
                params=(scenario_id,),
            )
            exec_counts = pd.read_sql_query(
                f'SELECT id_scenario, id_region, id_production_unit, id_process, {columns} '
                'FROM process_execution_count WHERE id_scenario = ?',
                conn,
                params=(scenario_id,),
            )
        exec_counts = self._keep_sector_units(exec_counts, database_path)
        excluded = self._config.internal_carrier_ids | NON_ENERGY_CARRIER_IDS
        exports = exports[~exports['id_energy_carrier'].isin(excluded)]
        sector_units = {pu for units in self._production_units_by_region(exec_counts).values() for pu in units}
        exports = exports[exports['id_production_unit'].isin(sector_units)]
        production = production[production['id_production_unit'].isin(sector_units)]
        ccs_flags = self._build_ccs_flags(exec_counts)
        self._prepare_split_shares(database_path, scenario_id, exec_counts)

        producers = production.groupby(['id_production_unit', 'id_energy_carrier'])
        attributed = []
        for row in exports.itertuples(index=False):
            key = (row.id_production_unit, row.id_energy_carrier)
            if key not in producers.groups:
                continue
            unit_producers = producers.get_group(key)
            for year, column in zip(self._years, self._year_columns, strict=True):
                sold_gj = float(getattr(row, column) or 0.0)
                produced = unit_producers.groupby('id_process')[column].sum()
                total = float(produced.sum())
                if sold_gj < MIN_SOLD_GJ or total <= 0:
                    continue
                has_ccs = ccs_flags.get((row.id_production_unit, row.id_region, year), False)
                for process_id, produced_gj in produced.items():
                    if produced_gj <= 0:
                        continue
                    technologies = self._technology_shares(
                        int(process_id), int(row.id_production_unit), int(row.id_region), year, has_ccs
                    )
                    for technology, share in technologies:
                        attributed.append(
                            ResultAttribution(
                                id_production_unit=int(row.id_production_unit),
                                id_region=int(row.id_region),
                                year=year,
                                technology=technology,
                                id_energy_carrier=int(row.id_energy_carrier),
                                value=sold_gj * float(produced_gj) / total * share,
                            )
                        )
        return attributed

    def attribute_investments(self, database_path: Path, scenario_id: int) -> list[ResultAttribution]:
        """
        Attribute investments to technologies.

        Only units that produce one of the sector's products in some model year count. Investments
        are picked by process id, and a route process can also run in a unit of another sector,
        e.g. methanol synthesis for the MtO route of a steam cracker, which never sells methanol.
        """
        self._detect_years(database_path)
        investments, exec_counts = self._read_investments_and_exec_counts(database_path, scenario_id)
        product_units = self._units_producing_sector_products(database_path, scenario_id)
        investments = investments[investments['id_production_unit'].isin(product_units)]
        investments = self._keep_sector_units(investments, database_path)
        self._prepare_split_shares(database_path, scenario_id, exec_counts)
        ccs_flags = self._build_ccs_flags(exec_counts)
        active_base_technology_counts = self._build_active_base_technology_counts(exec_counts)
        return self._attribute_by_process(investments, ccs_flags, active_base_technology_counts)

    def _keep_sector_units(self, df: pd.DataFrame, database_path: Path) -> pd.DataFrame:
        """Keep the rows of production units of the config's sectors (all rows if it names none)."""
        if not self._config.sector_ids:
            return df
        sector_ids = ', '.join(str(int(i)) for i in self._config.sector_ids)
        with closing(sqlite3.connect(database_path)) as conn, conn:
            rows = conn.execute(f'SELECT id_production_unit FROM production_unit WHERE id_sector IN ({sector_ids})').fetchall()
        return df[df['id_production_unit'].isin({int(row[0]) for row in rows})]

    def _units_producing_sector_products(self, database_path: Path, scenario_id: int) -> set[int]:
        """Return the production units that produce one of the sector's products in some model year."""
        product_ids = ', '.join(str(int(i)) for i in self._config.product_ids.values())
        produced = ' OR '.join(f'{column} > 0' for column in self._year_columns)
        with closing(sqlite3.connect(database_path)) as conn, conn:
            rows = conn.execute(
                f'SELECT DISTINCT id_production_unit FROM process_product_production_in_t '
                f'WHERE id_scenario = ? AND id_product IN ({product_ids}) AND ({produced})',
                (scenario_id,),
            ).fetchall()
        return {int(row[0]) for row in rows}

    def _read_investments_and_exec_counts(self, database_path: Path, scenario_id: int) -> tuple[pd.DataFrame, pd.DataFrame]:
        with closing(sqlite3.connect(database_path)) as conn, conn:
            investments = pd.read_sql_query(
                f"""
                SELECT id_scenario, id_region, id_production_unit, id_process,
                       {', '.join(self._year_columns)}
                FROM process_investment_in_euro
                WHERE id_scenario = ?
                """,
                conn,
                params=(scenario_id,),
            )
            exec_counts = pd.read_sql_query(
                f"""
                SELECT id_scenario, id_region, id_production_unit, id_process,
                       {', '.join(self._year_columns)}
                FROM process_execution_count
                WHERE id_scenario = ?
                """,
                conn,
                params=(scenario_id,),
            )
        return investments, exec_counts

    def _attribute_by_process(
        self,
        data: pd.DataFrame,
        ccs_flags: dict[tuple[int, int, int], bool],
        active_base_technology_counts: dict[tuple[int, int, int], dict[str, float]],
    ) -> list[ResultAttribution]:
        """
        Attribute investment data to technologies, per the specific process that incurred it.

        A generic add-on process has no base technology of its own, so its investment - a single
        euro amount that must sum correctly across routes, unlike production/final-energy which
        already have one physical value per route - is split across every base route active in
        that production unit/year, proportional to each route's share of execution count there,
        rather than attributed wholesale to one route or duplicated onto all of them.
        """
        attributed = []
        for _, row in data.iterrows():
            pu_id = int(row['id_production_unit'])
            region_id = int(row['id_region'])
            process_id = int(row['id_process'])

            for year_col, year in zip(self._year_columns, self._years, strict=False):
                value = row[year_col]
                if pd.isna(value) or value == 0:
                    continue

                key = (pu_id, region_id, year)

                if process_id in self._config.ccs_process_ids:
                    technology_counts = active_base_technology_counts.get(key, {})
                    total_count = sum(technology_counts.values())
                    if total_count <= 0:
                        continue
                    for base_name, count in technology_counts.items():
                        ccs_name = self._config.ccs_variant_of.get(base_name, base_name)
                        product_key = self._config.technology_to_product_key.get(base_name)
                        if product_key is None:
                            continue
                        technology = Technology(
                            name=ccs_name,
                            product_id=self._config.product_ids[product_key],
                            has_ccs=True,
                        )
                        attributed.append(
                            ResultAttribution(
                                id_production_unit=pu_id,
                                id_region=region_id,
                                year=year,
                                technology=technology,
                                id_energy_carrier=process_id,
                                value=float(value) * (count / total_count),
                            )
                        )
                    continue

                has_ccs = ccs_flags.get(key, False)
                for technology, share in self._technology_shares(process_id, pu_id, region_id, year, has_ccs):
                    attributed.append(
                        ResultAttribution(
                            id_production_unit=pu_id,
                            id_region=region_id,
                            year=year,
                            technology=technology,
                            id_energy_carrier=process_id,
                            value=float(value) * share,
                        )
                    )

        return attributed

    # -- presence check ---------------------------------------------------------------------

    def has_sector_data(self, database_path: Path) -> bool:
        """Check if the database contains any of this sector's product ids as actual process output."""
        product_ids_sql = ', '.join(str(p) for p in self._config.product_ids.values())
        with closing(sqlite3.connect(database_path)) as conn, conn:
            result = conn.execute(
                f'SELECT COUNT(*) FROM process_product_production_in_t WHERE id_product IN ({product_ids_sql})'
            ).fetchone()
            return result[0] > 0 if result else False
