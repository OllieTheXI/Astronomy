"""Validated CSV import for one database table at a time."""

import csv
from io import StringIO
import json
import sqlite3

from astrosolver.db.schema import V4_TABLES
from astrosolver.ingestion.json_importer import ImportReport, import_records


def import_csv(
    connection: sqlite3.Connection,
    table: str,
    payload: str,
) -> ImportReport:
    if table not in V4_TABLES:
        return ImportReport({}, (), (f"unsupported table {table!r}",), True)
    try:
        reader = csv.DictReader(StringIO(payload, newline=""))
        if not reader.fieldnames:
            return ImportReport({}, (), ("CSV file is missing a header row",), True)
        records = []
        for row_number, row in enumerate(reader, start=2):
            if None in row:
                raise ValueError(f"CSV row {row_number} has extra values")
            parsed: dict[str, object] = {
                key: (value if value != "" else None)
                for key, value in row.items()
                if key is not None
            }
            if table == "equations" and parsed.get("variables") is not None:
                parsed["variables"] = json.loads(
                    str(parsed["variables"]),
                    parse_float=str,
                    parse_constant=_reject_json_constant,
                )
            records.append(parsed)
    except (csv.Error, json.JSONDecodeError, ValueError) as error:
        return ImportReport({}, (), (str(error),), True)
    return import_records(connection, table, records)


def _reject_json_constant(value: str) -> object:
    raise ValueError(f"{value} is not a valid JSON number")
