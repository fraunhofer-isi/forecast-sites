# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

"""
Pulp and paper's SectorConfig for the generic sector_iamc export framework.

Pulp and paper are separate chains in the model (paper machines buy "Proxy pulp", pulp mills sell
their pulp), so the routes are the pulp types and paper grades, and the energy of paper ends at the
pulp it uses. CCS (3040) is an add-on to any route.
"""

from __future__ import annotations

from result.sector_iamc.sector_config import SectorConfig

# id_process -> (route, product key, id_product); each route makes one product.
ROUTES = {
    3110: ('Mechanical pulp', 'mechanical_pulp', 310),
    3120: ('Chemical pulp', 'chemical_pulp', 311),
    3130: ('Recycled pulp', 'recycled_pulp', 312),
    3210: ('Boards and packaging', 'boards_and_packaging', 320),
    3220: ('Graphic paper', 'graphic_paper', 321),
    3230: ('Tissue and other paper', 'special_and_other_paper', 322),
}

PAPER_SECTOR_CONFIG = SectorConfig(
    sector_name='paper',
    product_ids={key: product for _, key, product in ROUTES.values()},
    commodity_labels={product: route for route, _, product in ROUTES.values()},
    process_to_technology={process: route for process, (route, _, _) in ROUTES.items()},
    technology_to_product_key={route: key for route, key, _ in ROUTES.values()},
    ccs_process_ids=frozenset({3040}),
    ccs_variant_of={route: f'{route}-CCS' for route, _, _ in ROUTES.values()},
    # id_by_product: CO2 (high purity), CO2 (low purity), CO2 captured -- negative sell gain = CO2 transport and storage cost.
    co2_transport_storage_by_product_ids=frozenset({1, 2, 9}),
    sector_ids=frozenset({301}),
)
