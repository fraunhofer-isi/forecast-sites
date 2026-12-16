# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

"""The sectors exported by the generic sector_iamc framework, one SectorConfig each."""

from __future__ import annotations

from result.cement_iamc.cement_technology import CEMENT_SECTOR_CONFIG
from result.glass_iamc.glass_technology import GLASS_SECTOR_CONFIG
from result.lime_iamc.lime_technology import LIME_SECTOR_CONFIG
from result.olefins_iamc.olefins_technology import OLEFINS_SECTOR_CONFIG
from result.paper_iamc.paper_technology import PAPER_SECTOR_CONFIG
from result.sector_iamc.sector_iamc_exporter import export_sector_iamc
from result.steel_iamc.steel_technology import STEEL_SECTOR_CONFIG

SECTOR_CONFIGS = [
    STEEL_SECTOR_CONFIG,
    CEMENT_SECTOR_CONFIG,
    LIME_SECTOR_CONFIG,
    GLASS_SECTOR_CONFIG,
    PAPER_SECTOR_CONFIG,
    OLEFINS_SECTOR_CONFIG,
]


def export_configured_sectors_iamc(id_scenario: int, simulation_options) -> None:
    """Export every configured sector; a sector without data in the run writes nothing."""
    for config in SECTOR_CONFIGS:
        export_sector_iamc(id_scenario, simulation_options, config)
