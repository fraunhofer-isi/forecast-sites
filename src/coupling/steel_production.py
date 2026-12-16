# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

"""
Couple the steel production mandates of a dataset to REMIND-MFA or EU-MFA. Two alternatives; both set the same mandates.

EU-MFA (growth on the dataset's own baseline): the start-year mandates of the dataset are the baseline
(they are fitted to production statistics). For the interim and end year, EU-MFA's growth relative to the
start year is applied to EU27+UK: secondary steel grows with the scrap available to the steel industry
(waste_management__available_scrap_sysenv), all steel with the domestic steel supply
(sysenv__steel_product_market), primary steel = all - secondary. Each production unit keeps its share of
the baseline. Only growth rates are used, so EU-MFA's steel products versus crude steel cancel out.

REMIND-MFA (absolute EUR totals): for every year, REMIND's EUR production of a route is distributed over
the production units of EU27+UK in proportion to their capacity for the route's product. Caveat: in the
REMIND-MFA export used so far, the files bof_production__forming and eaf_production__forming had their
routes swapped (eaf_... matched real primary production); the default flows below read them swapped.
Even then, REMIND's secondary production was 22-46 % below the statistics.

Production units outside EU27+UK and all other products keep their mandates.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from coupling.dataset import copy_dataset, read_table, write_table
from coupling.mfa import (
    EU27_AND_UK,
    MANDATE_COLUMNS,
    PRIMARY_STEEL,
    SECONDARY_STEEL,
    capacity_weights,
    read_eumfa_total,
    read_remind_flow,
    units_in_regions,
)

if TYPE_CHECKING:
    from pathlib import Path

    import pandas as pd

MAPPING_TABLE = 'production_unit_product_mapping_in_t'
TABLES = ['id_region', 'site', 'production_unit', 'sub_production_unit', 'process_product_output_in_t_per_process_count']

EUMFA_TOTAL_FLOW = 'sysenv__steel_product_market'
EUMFA_SCRAP_FLOW = 'waste_management__available_scrap_sysenv'

# Product -> REMIND-MFA flow; read swapped, see the module docstring.
REMIND_FLOWS = {PRIMARY_STEEL: 'eaf_production__forming', SECONDARY_STEEL: 'bof_production__forming'}


@dataclass(frozen=True)
class SteelCoupling:
    input_dir: Path
    output_dir: Path
    results_dir: Path
    years: dict[str, int]  # 'start', 'interim', 'end' -> year of the run
    region_names: frozenset[str] = EU27_AND_UK
    remind_region: str = 'EUR'
    remind_flows: dict[int, str] = field(default_factory=lambda: dict(REMIND_FLOWS))


def couple_eumfa(config: SteelCoupling) -> None:
    """Write the dataset with EU-MFA growth on the start-year mandates to config.output_dir."""
    copy_dataset(config.input_dir, config.output_dir)
    dataset = _read(config)
    mapping = dataset[MAPPING_TABLE]
    start = config.years['start']
    later = [config.years['interim'], config.years['end']]
    total = read_eumfa_total(config.results_dir, EUMFA_TOTAL_FLOW, [start, *later])
    scrap = read_eumfa_total(config.results_dir, EUMFA_SCRAP_FLOW, [start, *later])

    scoped = mapping['id_production_unit'].isin(units_in_regions(dataset, config.region_names))
    start_column = MANDATE_COLUMNS['start']
    primary = scoped & (mapping['id_product'] == PRIMARY_STEEL)
    secondary = scoped & (mapping['id_product'] == SECONDARY_STEEL)
    primary_base = float(mapping.loc[primary, start_column].sum())
    secondary_base = float(mapping.loc[secondary, start_column].sum())
    for period in ('interim', 'end'):
        year = config.years[period]
        secondary_target = secondary_base * scrap[year] / scrap[start]
        primary_target = (primary_base + secondary_base) * total[year] / total[start] - secondary_target
        for rows, base, target in ((primary, primary_base, primary_target), (secondary, secondary_base, secondary_target)):
            if base > 0:
                mapping.loc[rows, MANDATE_COLUMNS[period]] = mapping.loc[rows, start_column] * target / base
        logging.info(
            '%d: primary %.1f -> %.1f Mt, secondary %.1f -> %.1f Mt (EU27+UK, EU-MFA growth since %d)',
            year,
            primary_base / 1e6,
            primary_target / 1e6,
            secondary_base / 1e6,
            secondary_target / 1e6,
            start,
        )
    write_table(mapping, config.output_dir, MAPPING_TABLE)


def couple_remind(config: SteelCoupling) -> None:
    """Write the dataset with REMIND-MFA's EUR production distributed by capacity to config.output_dir."""
    copy_dataset(config.input_dir, config.output_dir)
    dataset = _read(config)
    mapping = dataset[MAPPING_TABLE]
    scoped_units = units_in_regions(dataset, config.region_names)
    for product_id, flow_name in config.remind_flows.items():
        target = read_remind_flow(config.results_dir, flow_name, config.remind_region, list(config.years.values()))
        rows = (mapping['id_product'] == product_id) & mapping['id_production_unit'].isin(scoped_units)
        weights = mapping.loc[rows, 'id_production_unit'].map(capacity_weights(dataset, product_id)).fillna(0.0)
        if weights.sum() <= 0:
            message = f'product {product_id}: no production unit in the regions has capacity for it'
            raise ValueError(message)
        for period, column in MANDATE_COLUMNS.items():
            mapping.loc[rows, column] = (weights / weights.sum() * target[config.years[period]]).to_numpy()
        logging.info(
            'product %d: %d production units set to REMIND-MFA %s (%s)',
            product_id,
            int(rows.sum()),
            flow_name,
            config.remind_region,
        )
    write_table(mapping, config.output_dir, MAPPING_TABLE)


def _read(config: SteelCoupling) -> dict[str, pd.DataFrame]:
    return {name: read_table(config.output_dir, name) for name in [*TABLES, MAPPING_TABLE]}
