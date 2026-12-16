# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

"""
Export industry results in IAMC format (table industry_iamc): energy, CO2 and production per country.

Variables follow the IAMC template of the OPEN-PROM team. All variables of all regions of the run are written,
also when their value is zero, so that a missing row never means "not reported". Definitions and deviations are
listed in NOTES; they are also written to the sheet "notes" of industry_iamc.xlsx, so that they travel with the data.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pandas as pd

from result.iamc_formatter import save_iamc_table
from result.iamc_mappings import FORECAST_MODEL_NAME, region_name_to_iamc_code, resolve_scenario_name
from result.industry_iamc.industry_iamc_energy import ENERGY_UNIT, energy_values, energy_variables, read_energy
from result.industry_iamc.industry_iamc_mapping import (
    PRODUCTION_NAMES,
    PRODUCTION_TOTALS,
    SECTORS,
    sector_levels,
)
from result.sector_iamc.configured_sectors import SECTOR_CONFIGS
from result.sector_iamc.model_years import detect_years
from result.sector_iamc.sector_iamc_exporter import read_scenario_table
from utils import data_frame_utils

TABLE_NAME = 'industry_iamc'
EMISSION_UNIT = 'Mt CO2/yr'
PRODUCTION_UNIT = 'Mt/yr'
T_PER_MT = 1e6
YEAR_PREFIX = 'Y'
MIN_T = 1.0
NOTES_SHEET = 'notes'

NOTES = [
    'Variables follow the IAMC template of the OPEN-PROM team: Final Energy|Industry|<sector>|<energy form>, '
    '...|<sector>|<product>|<energy form> and ...|<sector>|<product>|<route>|<energy form>; the same for '
    'Final Energy|Non-Energy Use. Each level adds up to the level above.',
    'All variables of all regions of the run are reported, also with the value zero. A region of the model that is not '
    'in the table has no production units in the database (Malta, Turkey, Liechtenstein, Iceland, Serbia) or was not run.',
    'The basis is the net purchased amount of each energy carrier. Final Energy|Industry is the part of the purchases '
    'used as energy, Final Energy|Non-Energy Use the part used as feedstock (non-combustion); together they are the '
    'purchases. A purchase is labelled by the process that first consumes it: a feedstock that leaves the process as '
    'an energy carrier (e.g. derived gases of a steam cracker, burnt in its furnace) is not reclassified.',
    'Energy forms are those of OPEN-PROM (Natural Gas, Hard Coal, Coke and Other Solids, Lignite, Other Gases, '
    'Biomass and Waste, Residual Fuel Oil, Crude Oil and Feedstocks, Liquefied Petroleum Gas, Other Liquids, Methanol, '
    'Steam, Hydrogen, Electricity, Solar, Geothermal and other renewable sources). Naphtha is Crude Oil and Feedstocks, '
    'ethane and derived gases are Other Gases, renewable and fossil carriers of one form are summed.',
    'Sectors are those of the template (Iron and Steel, Non Metallic Minerals, Chemicals & Petrochemicals, '
    'Paper and Pulp). Cement, lime and glass are products of Non Metallic Minerals, ammonia, methanol and '
    'high-value chemicals products of Chemicals & Petrochemicals. Lime and the grades of glass and paper are '
    'project-specific levels: glass and paper are summed over their grades (flat, container and special glass; '
    'graphic, packaging and other paper).',
    'Olefins (ethylene, propylene and C4) and aromatics (BTX) of one steam cracker cannot be separated in the energy '
    'variables: their energy is reported under the product High-Value Chemicals. Production is reported for '
    'High-Value Chemicals|Olefins, |BTX and the total. If ethylene is used as a proxy for all HVCs, add BTX and olefins.',
    'Exceptions to the process data: the coal of the blast furnace (reducing agent) is feedstock in the process data but '
    'reported as Final Energy of steel (its carbon leaves in the blast furnace gas, which is counted where it is burned or '
    'sold). Natural gas of the ammonia steam methane reformer is non-energy use (85 % feedstock, 15 % fuel as in the '
    'process variant with CCS); its CO2 is a process emission.',
    'The route "Fuel of sold co-products" holds the fuel behind carriers that a production unit sells (e.g. hydrogen of '
    'a steam cracker): it is not attributed to a technology route; the sold carriers are reported in the tables '
    '<sector>_sold_co_products. Steel includes coke ovens and blast furnaces; its derived gases are sent to a power '
    'plant outside the boundary (sold co-product).',
    'Pulp and paper are separate chains in the model: paper machines buy their pulp, pulp mills sell theirs, so the '
    'energy of paper does not include the energy of making pulp, also at integrated sites.',
    'Emissions|CO2|Energy|Demand|Industry|<sector> = energy-related direct emissions minus their captured part. '
    'Direct emissions INCLUDE the CO2 of biomass and other biogenic carriers (e.g. solid biomass 0.1 t CO2/GJ). '
    'Biomass can also be used as feedstock, so its carbon is not subtracted here; see Carbon Balance. '
    'Emissions|CO2|Industrial Processes|<sector> = process emissions minus their captured part. Only CO2 is modelled.',
    'Carbon Capture|Energy|Demand|Industry|<sector> and Carbon Capture|Industrial Processes|<sector> = captured CO2. '
    'The model does not record whether captured CO2 stems from fuel or from the process: the captured CO2 of a '
    'production unit is split in proportion to its energy-related and process emissions in that year.',
    'Emissions|CO2|Industry|<sector>|Carbon Balance (project-specific) = direct emissions - captured CO2 '
    '- renewably bound CO2 + downstream emissions, i.e. including the CO2 that the products release later, '
    'outside industry. Do not add it to emissions of other sectors (double counting).',
    'Emission variables of a template sector with several sectors of the database (Non Metallic Minerals, Chemicals & '
    'Petrochemicals) are also reported per product (<sector>|Cement, |Lime, |Glass, |Ammonia, |Methanol, '
    '|High-Value Chemicals).',
    'Production = output of the product by the processes of the production units of the sector.',
]

UNIT_KEYS = ['id_region', 'id_sector', 'id_production_unit', 'year']
SECTOR_KEYS = ['id_region', 'id_sector', 'year']

EMISSION_PATTERNS = {
    'energy': 'Emissions|CO2|Energy|Demand|Industry|{}',
    'process': 'Emissions|CO2|Industrial Processes|{}',
    'capture_energy': 'Carbon Capture|Energy|Demand|Industry|{}',
    'capture_process': 'Carbon Capture|Industrial Processes|{}',
    'balance': 'Emissions|CO2|Industry|{}|Carbon Balance',
}


def export_industry_iamc(id_scenario: int, simulation_options) -> None:
    output_path = Path(simulation_options['output_directory'])
    database_path = output_path / 'output.sqlite'
    if not database_path.is_file():
        return

    regions = _read_run_regions(database_path, id_scenario)
    if not regions:
        return
    configs = _configs()
    values = pd.concat(
        [
            energy_values(read_energy(database_path, id_scenario, configs)),
            emission_values(_read_emissions(database_path, id_scenario)),
            production_values(_read_production(database_path, id_scenario)),
        ],
        ignore_index=True,
    )
    scenario_name = resolve_scenario_name(id_scenario, read_scenario_table(database_path))
    wide = wide_table(values, all_variables(configs), regions, detect_years(database_path), scenario_name)
    save_iamc_table(wide, output_path, TABLE_NAME)
    _write_notes_sheet(output_path / f'{TABLE_NAME}.xlsx')


def _configs() -> list:
    from result.ammonia_methanol_iamc.ammonia_methanol_technology import AMMONIA_METHANOL_SECTOR_CONFIG  # noqa: PLC0415

    return [*SECTOR_CONFIGS, AMMONIA_METHANOL_SECTOR_CONFIG]


def all_variables(configs: list) -> list[str]:
    """Return every variable of the table (energy, emissions, production), for the zero-filled output."""
    sectors = list(dict.fromkeys(name for id_sector in SECTORS for name in sector_levels(id_sector)))
    emissions = [pattern.format(sector) for pattern in EMISSION_PATTERNS.values() for sector in sectors]
    production = [f'Production|{name}' for name in dict.fromkeys([*PRODUCTION_NAMES.values(), *PRODUCTION_TOTALS])]
    return [*energy_variables(configs), *emissions, *production]


def variable_unit(variable: str) -> str:
    if variable.startswith('Final Energy'):
        return ENERGY_UNIT
    if variable.startswith('Production'):
        return PRODUCTION_UNIT
    return EMISSION_UNIT


def wide_table(
    values: pd.DataFrame, variables: list[str], regions: dict[int, str], years: list[int], scenario_name: str
) -> pd.DataFrame:
    """
    Return the IAMC table: one row per region and variable (also with zeros), one column per year.

    values: id_region, variable, year, value. Variables of values that are not in `variables` are added.
    """
    all_names = list(dict.fromkeys([*variables, *values['variable'].unique()]))
    index = pd.MultiIndex.from_product([sorted(regions), all_names], names=['id_region', 'variable'])
    wide = values.pivot_table(index=['id_region', 'variable'], columns='year', values='value', aggfunc='sum')
    wide = wide.reindex(index).reindex(columns=years).fillna(0.0).reset_index()
    wide.insert(0, 'model', FORECAST_MODEL_NAME)
    wide.insert(1, 'scenario', scenario_name)
    wide.insert(2, 'region', [region_name_to_iamc_code(regions[int(i)]) for i in wide.pop('id_region')])
    wide.insert(4, 'unit', [variable_unit(name) for name in wide['variable']])
    wide.columns = [column if isinstance(column, str) else int(column) for column in wide.columns]
    return wide


def _write_notes_sheet(excel_path: Path) -> None:
    """Add the definitions and deviations (NOTES) as a second sheet of the exported Excel file."""
    notes = pd.DataFrame({'note': NOTES})
    with pd.ExcelWriter(excel_path, mode='a', engine='openpyxl', if_sheet_exists='replace') as writer:
        notes.to_excel(writer, sheet_name=NOTES_SHEET, index=False)


def production_values(production: pd.DataFrame) -> pd.DataFrame:
    """
    Return "Production|<name>" as id_region, variable, year, value (Mt/yr) from the product output of the units.

    production: id_region, id_sector, id_product and one Y<year> column per model year, in t.
    Only products of PRODUCTION_NAMES made in units of a sector of SECTORS count.
    """
    production = production[production['id_sector'].isin(SECTORS) & production['id_product'].isin(PRODUCTION_NAMES)]
    long_df = _long(production, ['id_region', 'id_product'], 't')
    long_df['name'] = long_df['id_product'].map(PRODUCTION_NAMES)
    by_name = long_df.groupby(['id_region', 'name', 'year'], as_index=False)['t'].sum()
    totals = [
        by_name[by_name['name'].isin(parts)].groupby(['id_region', 'year'], as_index=False)['t'].sum().assign(name=total)
        for total, parts in PRODUCTION_TOTALS.items()
    ]
    combined = pd.concat([by_name, *totals], ignore_index=True)
    combined = combined[combined['t'].abs() >= MIN_T]
    return pd.DataFrame(
        {
            'id_region': combined['id_region'],
            'variable': 'Production|' + combined['name'],
            'year': combined['year'],
            'value': combined['t'] / T_PER_MT,
        }
    )


def emission_values(emissions: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """
    Return the CO2 variables as id_region, variable, year, value (Mt CO2/yr) per sector of the template and per product.

    emissions: 'energy', 'process', 'captured' with id_region, id_sector, id_production_unit and
    'renewably_bound', 'downstream' with id_region, id_sector; each with one Y<year> column per year, in t CO2.
    """
    sectors = _sector_emissions(emissions)
    quantities = {
        'energy': sectors['energy'] - sectors['captured_energy'],
        'process': sectors['process'] - sectors['captured_process'],
        'capture_energy': sectors['captured_energy'],
        'capture_process': sectors['captured_process'],
        'balance': sectors['energy']
        + sectors['process']
        - sectors['captured']
        - sectors['renewably_bound']
        + sectors['downstream'],
    }
    frames = []
    for key, pattern in EMISSION_PATTERNS.items():
        for position in (0, 1):
            names = sectors['id_sector'].map(lambda i, p=position: [*sector_levels(int(i)), None][p])
            frame = pd.DataFrame(
                {'id_region': sectors['id_region'], 'name': names, 'year': sectors['year'], 'value': quantities[key]}
            ).dropna(subset=['name'])
            frames.append(frame.assign(variable=frame['name'].map(pattern.format)).drop(columns='name'))
    combined = pd.concat(frames, ignore_index=True)
    combined = combined.groupby(['id_region', 'variable', 'year'], as_index=False)['value'].sum()
    combined = combined[combined['value'].abs() >= MIN_T]
    combined['value'] = combined['value'] / T_PER_MT
    return combined


def _sector_emissions(emissions: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Sum the emissions per region, sector and year; split the captured CO2 of each unit into energy and process part."""
    units = None
    for key in ('energy', 'process', 'captured'):
        frame = _long(emissions[key], UNIT_KEYS[:-1], key)
        units = frame if units is None else units.merge(frame, how='outer', on=UNIT_KEYS)
    units = units.fillna(0.0)
    direct = units['energy'] + units['process']
    energy_share = (units['energy'] / direct.where(direct > 0)).fillna(1.0)
    units['captured_energy'] = units['captured'] * energy_share
    units['captured_process'] = units['captured'] - units['captured_energy']

    value_columns = ['energy', 'process', 'captured', 'captured_energy', 'captured_process']
    sectors = units.groupby(SECTOR_KEYS, as_index=False)[value_columns].sum()
    for key in ('renewably_bound', 'downstream'):
        sectors = sectors.merge(_long(emissions[key], SECTOR_KEYS[:-1], key), how='left', on=SECTOR_KEYS)
    sectors = sectors.fillna(0.0)
    return sectors[sectors['id_sector'].isin(SECTORS)].reset_index(drop=True)


def _long(df: pd.DataFrame, id_columns: list[str], value_name: str) -> pd.DataFrame:
    """Sum df over id_columns and melt its Y<year> columns to a column 'year' (int) and a column value_name."""
    year_columns = [column for column in df.columns if str(column).startswith(YEAR_PREFIX)]
    grouped = df.groupby(id_columns, as_index=False)[year_columns].sum()
    long_df = grouped.melt(id_vars=id_columns, value_vars=year_columns, var_name='year', value_name=value_name)
    long_df['year'] = long_df['year'].str.removeprefix(YEAR_PREFIX).astype(int)
    return long_df


def _read_emissions(database_path: Path, id_scenario: int) -> dict[str, pd.DataFrame]:
    process_tables = {
        'energy': 'process_direct_energy_emission_in_t_co2',
        'process': 'process_direct_non_energy_emission_in_t_co2',
        'captured': 'process_captured_emission_in_t_co2',
    }
    sector_tables = {
        'renewably_bound': 'sector_renewably_bound_co2_emission_in_t_co2',
        'downstream': 'sector_downstream_emission_in_t_co2',
    }
    emissions = {}
    with closing(sqlite3.connect(database_path)) as conn, conn:
        for key, table in process_tables.items():
            query = (
                f'SELECT e.*, u.id_sector FROM {table} e JOIN production_unit u '
                'ON u.id_production_unit = e.id_production_unit WHERE e.id_scenario = ?'
            )
            emissions[key] = _read_or_empty(conn, query, id_scenario, UNIT_KEYS[:-1])
        for key, table in sector_tables.items():
            query = f'SELECT * FROM {table} WHERE id_scenario = ?'
            emissions[key] = _read_or_empty(conn, query, id_scenario, SECTOR_KEYS[:-1])
    return emissions


def _read_production(database_path: Path, id_scenario: int) -> pd.DataFrame:
    query = (
        'SELECT p.*, u.id_sector FROM process_product_production_in_t p JOIN production_unit u '
        'ON u.id_production_unit = p.id_production_unit WHERE p.id_scenario = ?'
    )
    with closing(sqlite3.connect(database_path)) as conn, conn:
        return _read_or_empty(conn, query, id_scenario, ['id_region', 'id_sector', 'id_product'])


def _read_or_empty(conn: sqlite3.Connection, query: str, id_scenario: int, columns: list[str]) -> pd.DataFrame:
    try:
        return pd.read_sql_query(query, conn, params=(id_scenario,))
    except (sqlite3.OperationalError, pd.errors.DatabaseError):
        return pd.DataFrame(columns=columns)


def _read_run_regions(database_path: Path, id_scenario: int) -> dict[int, str]:
    """Return {id_region: name} of the regions that were run (they have results), from the id_region input table."""
    with closing(sqlite3.connect(database_path)) as conn, conn:
        regions = pd.read_sql_query('SELECT * FROM id_region', conn)
        run = _read_or_empty(
            conn, 'SELECT DISTINCT id_region FROM process_execution_count WHERE id_scenario = ?', id_scenario, ['id_region']
        )
    names = data_frame_utils.id_name_mapping(regions, 'region')
    return {int(i): names[int(i)] for i in run['id_region'] if int(i) in names}
