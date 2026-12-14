# SPDX-FileCopyrightText: 2026 Fraunhofer-Gesellschaft e.V., München
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# AI-assisted code generation was used during development.

import pytest

from input.csv_encoding import CSV_WRITE_ENCODING, LEGACY_CSV_ENCODING, csv_read_encoding


@pytest.mark.parametrize(
    ('content', 'expected'),
    [
        ('id,name\n1,Großbreitenbach\n'.encode(), 'utf-8-sig'),
        ('\ufeffid,name\n1,Łódź\n'.encode(), 'utf-8-sig'),
        (b'id,name\n1,North\n', 'utf-8-sig'),
        ('id,name\n1,Müller\n'.encode('latin-1'), LEGACY_CSV_ENCODING),
    ],
    ids=['utf-8', 'utf-8 with byte-order mark', 'ascii', 'latin-1'],
)
def test_csv_read_encoding(tmp_path, content, expected):
    path = tmp_path / 'table.csv'
    path.write_bytes(content)

    assert csv_read_encoding(path) == expected


@pytest.mark.parametrize('name', ['Großbreitenbach', 'Müller – Süd', 'Łódź', 'ΑΒΓ Δέλτα'])
def test_written_name_reads_back_unchanged(tmp_path, name):
    path = tmp_path / 'id_site.csv'
    path.write_text(f'id,name\n1,{name}\n', encoding=CSV_WRITE_ENCODING)

    assert path.read_text(encoding=csv_read_encoding(path)).splitlines()[1] == f'1,{name}'
