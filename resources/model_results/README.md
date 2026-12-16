<!-- SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# Results of other models (placeholders)

`scripts/couple.py` couples an input dataset to results of other models of the Transience project. These results
belong to the partners who computed them and are **not part of this repository**. The files here are empty
placeholders with the columns the scripts expect: replace them with the files you receive from the partners
(same names and columns), or pass other paths with `--openprom-file` / `--results-dir`.

| Folder | Model | File | Columns | Used by |
|---|---|---|---|---|
| `OPENPROM/` | OPEN-PROM (E3-Modelling) | `Prices&FinalEnergyBiomass.xlsx`, sheets `Prices` and `FinalEnergyBiomass` | `Model, Scenario, Region, Variable, Unit` and one column per year | `openprom-prices` |
| `REMIND_MFA/` | REMIND-MFA (PIK) | `eaf_production__forming.csv`, `bof_production__forming.csv` | `Time, Region, value` (t) | `steel-remind` |
| `EUMFA/` | EU-MFA | `sysenv__steel_product_market.csv` | `region, time, sector, intermediate, product, element, value` (kt) | `steel-eumfa` |
| | | `waste_management__available_scrap_sysenv.csv` | `region, time, intermediate, product, element, value` (kt) | `steel-eumfa` |

## Variables read

- **OPEN-PROM, sheet `Prices`** (k$2015/toe; only the ratio between years is used):
  `Price|Final Energy|Industry|<sector>|<carrier>` for the sectors Chemicals, Iron and Steel, Non Metallic Minerals and
  Paper and Pulp, and `Price|Primary Energy|Crude Oil and Feedstocks`. Regions are ISO3 codes (DEU, FRA, ...).
- **OPEN-PROM, sheet `FinalEnergyBiomass`** (Mtoe; only with `--biomass-availability`):
  `Final Energy|Industry|<sector>|Biomass and Waste`.
- **REMIND-MFA**: region `EUR` (European Union and United Kingdom). In the export used so far the two files had their
  routes swapped (`eaf_production__forming` matched primary production); the script reads them that way.
- **EU-MFA**: region `EU27+1`, element `All`; only the growth relative to the start year is used.

## The couplings

| Command | What it changes |
|---|---|
| `openprom-prices` | New scenario (copy of a base scenario). Purchase price after the reference year = base price in the reference year x OPEN-PROM price index, averaged over the four industry sectors, for every carrier with an OPEN-PROM price. Optionally solid biomass availability = OPEN-PROM biomass use. |
| `steel-eumfa` | Interim and end-year steel mandates (products 121, 123) of EU27+UK = start-year mandates x EU-MFA growth (secondary: available scrap, all steel: domestic steel supply). |
| `steel-remind` | All steel mandates (products 121, 123) of EU27+UK = REMIND-MFA EUR production, distributed by capacity. |

`steel-eumfa` and `steel-remind` set the same mandates: use one of them.
