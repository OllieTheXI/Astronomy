"""Offline JSON and CSV database export."""

import csv
from io import StringIO
import json
import sqlite3

from astrosolver.db.schema import V4_TABLES


def export_json(
    connection: sqlite3.Connection,
    tables: tuple[str, ...] | None = None,
    *,
    indent: int = 2,
) -> str:
    selected = tuple(sorted(V4_TABLES)) if tables is None else tables
    unknown = set(selected) - V4_TABLES
    if unknown:
        raise ValueError(f"unsupported tables: {', '.join(sorted(unknown))}")
    bundle = {
        table: [
            dict(zip((column[0] for column in cursor.description or ()), row))
            for row in cursor.fetchall()
        ]
        for table in selected
        for cursor in (connection.execute(f'SELECT * FROM "{table}" ORDER BY rowid'),)
    }
    return json.dumps(bundle, indent=indent, ensure_ascii=False)


def export_csv(connection: sqlite3.Connection, table: str) -> str:
    if table not in V4_TABLES:
        raise ValueError(f"unsupported table {table!r}")
    cursor = connection.execute(f'SELECT * FROM "{table}" ORDER BY rowid')
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow([column[0] for column in cursor.description or ()])
    writer.writerows(cursor.fetchall())
    return stream.getvalue()
