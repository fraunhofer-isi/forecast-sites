# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

"""
Model-year columns of an output database (Y2020, Y2025, ...).

They let the IAMC exporters work for any
simulation horizon instead of the formerly hard-coded 2025-2050.
"""

from __future__ import annotations

import re
import sqlite3
from contextlib import closing
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

DEFAULT_YEARS = [2025, 2030, 2035, 2040, 2045, 2050]
YEAR_COLUMN_PATTERN = re.compile(r'^Y(\d{4})$')
REFERENCE_TABLE = 'process_product_production_in_t'


def detect_years(database_path: str | Path) -> list[int]:
    """
    Return the years present as Y<year> columns in the reference result table.

    Falls back to DEFAULT_YEARS if the table or columns are missing.
    """
    with closing(sqlite3.connect(database_path)) as conn, conn:
        columns = [row[1] for row in conn.execute(f'PRAGMA table_info({REFERENCE_TABLE})')]
    years = sorted(int(m.group(1)) for c in columns if (m := YEAR_COLUMN_PATTERN.match(c)))
    return years or list(DEFAULT_YEARS)


def year_columns(years: list[int]) -> list[str]:
    return [f'Y{y}' for y in years]


def optional_year_columns_sql(conn: sqlite3.Connection, table: str, columns: list[str]) -> str | None:
    """
    Return the SELECT list for `columns` of an optional result table.

    Returns None if the table does not exist (result files written by older model versions).
    A year column missing from the table is selected as 0.0, so callers can treat it as zero.
    """
    existing = {row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')}
    if not existing:
        return None
    return ', '.join(column if column in existing else f'0.0 AS {column}' for column in columns)
