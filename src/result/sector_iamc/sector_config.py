# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

"""
Sector-agnostic configuration for the IAMC export framework.

A SectorConfig fully describes one product sector's technology taxonomy: which process IDs
make up which base route, which product each route's output counts towards, and (optionally)
which process IDs are a generic capture/"add-on" retrofit that can pair with any base route
(like CCS in steel) rather than a route of its own. Sectors without that add-on pattern (e.g.
ammonia/methanol today, which instead define a separate explicit route per CCS variant) simply
leave ccs_process_ids empty -- the attributor then never resolves a CCS variant for anything,
which is the correct no-op behaviour.

See steel_iamc/steel_technology.py for a concrete, worked example.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Technology:
    """A resolved technology for one attributed result row."""

    name: str
    product_id: int
    has_ccs: bool


@dataclass(frozen=True)
class CarrierSourceSplit:
    """
    Split a process's output by the suppliers of the carriers it consumes.

    The route of the process's output, energy and investment is then decided by who supplied these
    carriers in the same production unit/year: each producing process with its own technology (or its
    own split), each purchased carrier with purchased_technology. Example: olefins are made from an
    olefins carrier pool fed by steam crackers and MtO; MtO in turn by its methanol sources.
    """

    carrier_ids: frozenset[int]
    # purchased id_energy_carrier -> base technology of what was bought
    purchased_technology: dict[int, str] = field(default_factory=dict)


@dataclass(frozen=True)
class SectorConfig:
    sector_name: str

    # Logical product name -> id_product, e.g. {'raw_steel': 121, 'secondary_steel': 123}.
    product_ids: dict[str, int]

    # id_product -> display label for the production_cost table's "{product}|Production Cost"
    # variable and the route_share table's "product" column.
    commodity_labels: dict[int, str]

    # id_process -> base technology name, e.g. {1110: 'BF-BOF', 1222: 'Secondary EAF'}.
    # Processes not present here are ignored by the attributor (treated as not part of this
    # sector's technology taxonomy -- e.g. upstream/auxiliary processes with no route of their
    # own, or another sector's processes in the same multi-sector database).
    process_to_technology: dict[int, str]

    # base technology name -> logical product name (key into product_ids), e.g.
    # {'BF-BOF': 'raw_steel', 'Secondary EAF': 'secondary_steel'}.
    technology_to_product_key: dict[str, str]

    # technology name -> IAMC display label. Names absent here are used as-is.
    technology_labels: dict[str, str] = field(default_factory=dict)

    # Generic capture/retrofit process IDs with no base route of their own (steel: CCS, ids
    # 1-4). Empty for sectors that instead model each CCS variant as its own explicit route.
    ccs_process_ids: frozenset[int] = frozenset()

    # base technology name -> its +CCS variant name, e.g. {'BF-BOF': 'BF-BOF-CCS'}. Only
    # consulted for base names actually present in process_to_technology's values.
    ccs_variant_of: dict[str, str] = field(default_factory=dict)

    # Carrier IDs that are purely internal process-to-process flows (never actually purchased)
    # and must be excluded from final-energy attribution, e.g. steel's BF-wind/reducing-agent.
    internal_carrier_ids: frozenset[int] = frozenset()

    # Processes whose product output is shared by several routes that differ only in an upstream
    # switch process, e.g. steel's primary EAF (1220) makes the raw steel of both the H2- and the
    # NG-based DRI route. Maps the output-producing process id -> {switch process id -> base
    # technology}. The output is split across those technologies by the switch processes' execution
    # counts in the same production unit/year. Empty = the producing process's own technology.
    shared_output_split: dict[int, dict[int, str]] = field(default_factory=dict)

    # id_process -> CarrierSourceSplit (see there). The process also needs a fallback technology in
    # process_to_technology, used where no supplier is found.
    carrier_source_split: dict[int, CarrierSourceSplit] = field(default_factory=dict)

    # By-product ids whose sell gain is the CO2 transport-and-storage cost (the model books it as
    # a negative by-product sell gain, e.g. steel's "CO2 captured"). Counted as a production cost
    # (cost = -sell gain); all other sell gains, taxes and subsidies stay excluded.
    co2_transport_storage_by_product_ids: frozenset[int] = frozenset()

    # id_sector of the production units this config reports (production_unit.id_sector). Empty = all units.
    # Guards against route processes that also run in units of another sector (e.g. methanol
    # synthesis for the MtO route of a steam cracker).
    sector_ids: frozenset[int] = frozenset()

    # (id_process, id_energy_carrier) pairs whose FEEDSTOCK demand counts as energy use in the final energy export.
    # Only a label: the model is unchanged. Example: the blast furnace takes its coal as feedstock (reducing agent), but
    # the carbon leaves in the blast furnace gas, whose emissions are counted where it is burned or sold, so the coal
    # cannot become an energy demand of the model without counting its CO2 twice; it is still final energy of steel.
    feedstock_as_energy: frozenset[tuple[int, int]] = frozenset()

    # Output table name overrides, keyed by the logical table ('final_energy', 'production',
    # 'route_share', 'investments', 'production_cost'). Falls back to
    # "{sector_name}_{logical_key}" (route_share gets "_by_region_in_percent" appended) if a
    # key is omitted.
    table_names: dict[str, str] = field(default_factory=dict)

    def table_name(self, logical_key: str) -> str:
        if logical_key in self.table_names:
            return self.table_names[logical_key]
        if logical_key == 'route_share':
            return f'{self.sector_name}_route_share_by_region_in_percent'
        return f'{self.sector_name}_{logical_key}'

    def technology_label(self, technology_name: str) -> str:
        return self.technology_labels.get(technology_name, technology_name)
