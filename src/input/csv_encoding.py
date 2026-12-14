# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

"""
Text encoding of the CSV input files.

CSV files are written as UTF-8 (see sqlite_to_csv). Older input files may be Latin-1. A file is read as UTF-8 if all of it
is valid UTF-8 (a byte-order mark is skipped) and as Latin-1 otherwise, so both kinds are read correctly and an old Latin-1
file is read exactly as before. Reading a UTF-8 file as Latin-1 (and writing it back as UTF-8) garbles names such as
"Großbreitenbach" with every round trip.
"""

from pathlib import Path

CSV_WRITE_ENCODING = 'utf-8'
LEGACY_CSV_ENCODING = 'latin-1'
_UTF8_READ_ENCODING = 'utf-8-sig'  # like utf-8, but skips a byte-order mark at the start


def csv_read_encoding(path: str | Path) -> str:
    """Return the encoding to read the CSV file with: UTF-8 if the file is valid UTF-8, otherwise Latin-1."""
    try:
        Path(path).read_bytes().decode('utf-8')
    except UnicodeDecodeError:
        return LEGACY_CSV_ENCODING
    return _UTF8_READ_ENCODING
