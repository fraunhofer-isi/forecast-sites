# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

"""Every process of the Transience database that makes a sector's product belongs to a route of that sector."""

from pathlib import Path

import pandas as pd
import pytest

from result.sector_iamc.configured_sectors import SECTOR_CONFIGS

DATABASE = Path(__file__).parents[3] / 'resources' / 'input' / 'combined_transience_8sector'


@pytest.mark.skipif(not DATABASE.is_dir(), reason='Transience database not available')
@pytest.mark.parametrize('config', SECTOR_CONFIGS, ids=lambda config: config.sector_name)
def test_every_producer_of_a_sector_product_has_a_route(config):
    output = pd.read_csv(DATABASE / 'process_product_output_in_t_per_process_count.csv')
    makes_product = output['id_product'].isin(config.product_ids.values()) & (output.iloc[:, -1] > 0)
    producers = set(output.loc[makes_product, 'id_process'])
    assert producers <= set(config.process_to_technology)


@pytest.mark.skipif(not DATABASE.is_dir(), reason='Transience database not available')
def test_every_supplier_of_a_split_pool_has_a_route():
    from result.olefins_iamc.olefins_technology import OLEFINS_SECTOR_CONFIG

    output = pd.read_csv(DATABASE / 'process_energy_carrier_output_in_gj_per_process_count.csv')
    pools = {carrier for split in OLEFINS_SECTOR_CONFIG.carrier_source_split.values() for carrier in split.carrier_ids}
    supplies_pool = output['id_energy_carrier'].isin(pools) & (output.iloc[:, -1] > 0)
    suppliers = set(output.loc[supplies_pool, 'id_process'])
    assert suppliers <= set(OLEFINS_SECTOR_CONFIG.process_to_technology)
