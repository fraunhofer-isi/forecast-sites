# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

import pytest

from result.ammonia_methanol_iamc import ammonia_methanol_technology as technology


@pytest.mark.parametrize('route_processes', [technology.AMMONIA_ROUTE_PROCESSES, technology.METHANOL_ROUTE_PROCESSES])
def test_every_route_process_has_a_technology_of_the_same_product(route_processes):
    for process_ids in route_processes.values():
        for id_process in process_ids:
            assert id_process in technology.PROCESS_TO_TECHNOLOGY


def test_a_process_belongs_to_one_methanol_route_only():
    process_ids = [i for ids in technology.METHANOL_ROUTE_PROCESSES.values() for i in ids]
    assert len(process_ids) == len(set(process_ids))


def test_oil_gasification_is_a_methanol_route():
    technology_name = technology.PROCESS_TO_TECHNOLOGY[411367]  # HFO gasification to methanol
    assert technology_name == 'Oil gasification-derived'
    assert technology.TECHNOLOGY_TO_PRODUCT_KEY[technology_name] == 'methanol'
