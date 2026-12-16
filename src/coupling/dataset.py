# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

"""Copy, read and write a CSV input dataset for the coupling scripts; the input dataset is never changed."""

from __future__ import annotations

import shutil
from typing import TYPE_CHECKING

import pandas as pd

from input.csv_encoding import csv_read_encoding

if TYPE_CHECKING:
    from pathlib import Path


def copy_dataset(input_dir: Path, output_dir: Path) -> None:
    """Copy the CSV dataset input_dir to output_dir, which must not exist yet."""
    if output_dir.exists():
        message = f'{output_dir} exists already; choose a new output folder (the coupling never overwrites a dataset).'
        raise FileExistsError(message)
    shutil.copytree(input_dir, output_dir)


def read_table(dataset_dir: Path, name: str) -> pd.DataFrame:
    path = dataset_dir / f'{name}.csv'
    return pd.read_csv(path, encoding=csv_read_encoding(path))


def write_table(df: pd.DataFrame, dataset_dir: Path, name: str) -> None:
    df.to_csv(dataset_dir / f'{name}.csv', index=False, encoding='utf-8')


def year_columns(df: pd.DataFrame) -> list[int]:
    """Return the year columns of a table (columns named like 2025)."""
    return [int(column) for column in df.columns if str(column).isdigit()]
