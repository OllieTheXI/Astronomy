"""Migration from schema version 5 to version 6."""

import sqlite3

_MEASUREMENT_COLUMNS = {
    "uncertainty_plus": "TEXT",
    "uncertainty_minus": "TEXT",
    "band": "TEXT",
    "epoch": "TEXT",
}


def migrate_v5_to_v6(connection: sqlite3.Connection) -> None:
    """Add asymmetric measurement uncertainty and observing qualifiers."""
    rows = connection.execute(
        "SELECT name FROM sqlite_master WHERE type = ? AND name = ?",
        ("table", "object_measurements"),
    ).fetchall()
    if not rows:
        raise RuntimeError("Version 5 database is missing object_measurements")

    existing = {
        row[1]
        for row in connection.execute("PRAGMA table_info(object_measurements)")
    }
    missing = set(_MEASUREMENT_COLUMNS) - existing
    if missing and len(missing) != len(_MEASUREMENT_COLUMNS):
        raise RuntimeError(
            "Version 5 object_measurements has a partially upgraded column layout"
        )
    for column, sql_type in _MEASUREMENT_COLUMNS.items():
        if column in missing:
            connection.execute(
                f'ALTER TABLE object_measurements ADD COLUMN "{column}" {sql_type}'
            )
