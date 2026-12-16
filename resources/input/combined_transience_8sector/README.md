<!-- SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München -->
<!-- SPDX-License-Identifier: LicenseRef-Transience-Data -->

# Transience 8-sector input database

Input data set of FORECAST-Sites for the energy-intensive industry of Europe, prepared in the Horizon Europe project
[Transience](https://www.transience.eu/) (grant agreement No. 101137606).

> **Restricted use.** Unlike the model code (AGPL-3.0-or-later), this data set is **not** open data. It may only be
> used for work within the Transience project, see [LICENSES/LicenseRef-Transience-Data.txt](../../../LICENSES/LicenseRef-Transience-Data.txt).

## Contents

| Item              | Value                                                                                          |
|-------------------|------------------------------------------------------------------------------------------------|
| Sectors (8)       | 101 Steel, 301 Paper, 401 Cement, 402 Lime, 403 Glass, 501 Olefins & aromatics, 502 Ammonia, 503 Methanol |
| Production units  | 812 at 783 sites (steel 186, paper 122, cement 182, lime 212, glass 43, olefins 32, ammonia 28, methanol 7) |
| Regions           | 34 European countries (EU27, United Kingdom, Norway, Switzerland, Liechtenstein, Iceland, Turkey, Serbia); 29 of them have production units |
| Scenario          | 1 "Base scenario"                                                                              |
| Years             | 2015-2050                                                                                      |
| Format            | one UTF-8 CSV file per table, same table layout as the example set `resources/input/por`        |

Sector ids follow the FORECAST/Eurostat subsector numbering (subsector x 100 + n). Glass and paper plants are
aggregated to one production unit per product and country; all other sectors are modelled per plant.

## How to run

In `src/simulation_options.toml`:

```toml
input_mode = "CSV"
csv_input_directory = "./resources/input/combined_transience_8sector"
database_path = "./resources/input/combined_transience_8sector.sqlite"
scenario_ids = [1]
region_ids = [9]   # e.g. Germany; see id_region.csv
```

Malta (17), Turkey (28), Liechtenstein (31), Iceland (33) and Serbia (34) have no production units: leave them out of
`region_ids`, the model stops at a region without sites. All modelled regions:
`region_ids = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 29, 30, 32]`.

Check the files after an edit with `python check/check_csv_integrity.py resources/input/combined_transience_8sector`.

## Main assumptions

- **Plants:** closed and announced closures removed; steam cracker, ammonia and methanol plant lists reviewed against
  company and association information; cement plants and their commissioning years from the Global Energy Monitor
  cement tracker; lime kilns with production estimated from reported emissions (capacity = production / 0.75).
- **Minimum production:** ammonia and methanol per country from PRODCOM 2023-2025; steam crackers per plant, with
  aromatics coupled to olefins by the feed-slate yield; paper 75 % of capacity; lime = estimated production.
- **Availability:** solid biomass 2025 = Eurostat use of the modelled sectors, 2600 PJ in total in 2050, linear in
  between; non-renewable waste 2025 = Eurostat use, +10 % until 2050; hazardous waste not available.
- **CO2 price:** EU carbon price of the OPEN-PROM "NPI" scenario, 66 EUR/t (2025) to 90 EUR/t (2050), EUR 2024.
- **Ammonia:** the natural gas of the plain steam methane reformer (process 5120) is 85 % feedstock and 15 % fuel,
  like the process variant with CCS (5130); the CO2 of the feedstock is a process emission. Emissions and costs are
  the same as with the gas as energy demand.
- **Life extension:** old plants can run past their lifetime at a repair cost (life extension factor per process in
  `process.csv`).

## Sources

The data set contains values derived from the following sources. The sources themselves are not part of this
repository.

| Source | Used for | Licence / terms |
|--------|----------|-----------------|
| Fraunhofer ISI Site Database; Fraunhofer ISI Process Database | sites, production units, process data, energy carrier prices and availability | Fraunhofer ISI |
| Simplified, based on Fraunhofer ISI Site Database and Fraunhofer ISI Process Database | glass production units (one per product and country) | Fraunhofer ISI |
| Own research based on EU ETS data (EU Transaction Log / Union Registry, verified emissions, European Commission); Fraunhofer ISI Site Database | lime sites and production | © European Union, reuse authorised (Commission Decision 2011/833/EU) |
| Global Energy Monitor, Global Cement and Concrete Tracker | cement plants, commissioning years | CC BY 4.0 |
| Eurostat, energy balances (nrg_bal_c) and PRODCOM annual production data | biomass and waste availability, ammonia/methanol production | © European Union, reuse authorised (Commission Decision 2011/833/EU), source: Eurostat |
| Petrochemicals Europe, cracker capacity table; company reports | steam cracker capacities | public information, capacities only |
| Project data based on OPEN-PROM | CO2 price | Transience project data |

## Citation

Transience publications that use this data set or results computed with it should cite:

- Fraunhofer ISI (2026): FORECAST-Sites Transience 8-sector input database, version 1.0.
  https://github.com/fraunhofer-isi/forecast-sites/tree/transience
- Neuwirth, M. et al. (2024): Scientific Reports. https://www.nature.com/articles/s41598-024-78881-7
