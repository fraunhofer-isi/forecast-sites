# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

r"""
Couple a CSV input dataset to results of other models; writes a coupled copy, the input stays unchanged.

Usage (from the repository root):
    python scripts/couple.py openprom-prices --input resources/input/combined_transience_8sector \\
        --output resources/input/transience_openprom --base-scenario 1 --target-scenario 2
    python scripts/couple.py steel-eumfa --input ... --output ... --years 2025 2040 2050
    python scripts/couple.py steel-remind --input ... --output ... --years 2025 2040 2050

The results of the other models are not part of the repository; resources/model_results holds empty
placeholder files in the expected format (see resources/model_results/README.md).
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from coupling.openprom_prices import OpenPromCoupling, couple  # noqa: E402
from coupling.steel_production import SteelCoupling, couple_eumfa, couple_remind  # noqa: E402

MODEL_RESULTS = ROOT / 'resources' / 'model_results'


def main(arguments: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    commands = parser.add_subparsers(dest='command', required=True)

    prices = commands.add_parser('openprom-prices', help='new scenario with the relative price development of OPEN-PROM')
    _add_dataset_arguments(prices)
    prices.add_argument('--openprom-file', type=Path, default=MODEL_RESULTS / 'OPENPROM' / 'Prices&FinalEnergyBiomass.xlsx')
    prices.add_argument('--base-scenario', type=int, required=True)
    prices.add_argument('--target-scenario', type=int, required=True)
    prices.add_argument('--target-scenario-name', default='OPEN-PROM prices')
    prices.add_argument(
        '--reference-year', type=int, default=2025, help='year in which the price index is 1: start year of the run'
    )
    prices.add_argument('--biomass-availability', action='store_true', help='set solid biomass availability to OPEN-PROM use')

    for name, results, help_text in (
        ('steel-eumfa', 'EUMFA', 'steel mandates: EU-MFA growth on the start-year mandates'),
        ('steel-remind', 'REMIND_MFA', 'steel mandates: REMIND-MFA EUR production distributed by capacity'),
    ):
        steel = commands.add_parser(name, help=help_text)
        _add_dataset_arguments(steel)
        steel.add_argument('--results-dir', type=Path, default=MODEL_RESULTS / results)
        steel.add_argument('--years', type=int, nargs=3, required=True, metavar=('START', 'INTERIM', 'END'))

    args = parser.parse_args(arguments)
    if args.command == 'openprom-prices':
        couple(
            OpenPromCoupling(
                input_dir=args.input,
                output_dir=args.output,
                openprom_file=args.openprom_file,
                base_scenario=args.base_scenario,
                target_scenario=args.target_scenario,
                target_scenario_name=args.target_scenario_name,
                reference_year=args.reference_year,
                biomass_availability=args.biomass_availability,
            )
        )
        return
    config = SteelCoupling(
        input_dir=args.input,
        output_dir=args.output,
        results_dir=args.results_dir,
        years=dict(zip(('start', 'interim', 'end'), args.years, strict=True)),
    )
    (couple_eumfa if args.command == 'steel-eumfa' else couple_remind)(config)


def _add_dataset_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument('--input', type=Path, required=True, help='CSV input dataset (not changed)')
    parser.add_argument('--output', type=Path, required=True, help='new folder for the coupled dataset')


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO, format='%(message)s')
    main()
