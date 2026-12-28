"""Migration from schema version 3 to version 4."""

import sqlite3

from astrosolver.db.schema import V3_TABLES

_UNIQUE_LOCATOR_INDEXES = (
    """
    CREATE UNIQUE INDEX uq_object_source_locator
    ON object_sources (
        object_id,
        source_id,
        source_role,
        COALESCE(page, ''),
        COALESCE(chapter, ''),
        COALESCE(section, '')
    )
    """,
    """
    CREATE UNIQUE INDEX uq_concept_source_locator
    ON concept_sources (
        concept_id,
        source_id,
        source_role,
        COALESCE(page, ''),
        COALESCE(chapter, ''),
        COALESCE(section, '')
    )
    """,
)


def migrate_v3_to_v4(connection: sqlite3.Connection) -> None:
    """Prevent duplicate source links even when locator fields are NULL."""
    rows = connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' "
        "AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    existing_tables = {row[0] for row in rows}
    if not V3_TABLES.issubset(existing_tables):
        raise RuntimeError("Version 3 database is missing required tables")

    index_names = ("uq_object_source_locator", "uq_concept_source_locator")
    placeholders = ", ".join("?" for _ in index_names)
    conflicts = connection.execute(
        f"SELECT name FROM sqlite_master WHERE name IN ({placeholders})",
        index_names,
    ).fetchall()
    if conflicts:
        raise RuntimeError(
            "Version 3 database contains conflicting schema objects: "
            + ", ".join(sorted(row[0] for row in conflicts))
        )

    required_columns = {
        "object_sources": {
            "object_id",
            "source_id",
            "source_role",
            "page",
            "chapter",
            "section",
        },
        "concept_sources": {
            "concept_id",
            "source_id",
            "source_role",
            "page",
            "chapter",
            "section",
        },
    }
    for table, expected_columns in required_columns.items():
        columns = {
            row[1] for row in connection.execute(f"PRAGMA table_info({table})")
        }
        if not expected_columns.issubset(columns):
            raise RuntimeError(
                f"Version 3 table {table!r} has an unsupported column layout"
            )

    violations = connection.execute("PRAGMA foreign_key_check").fetchall()
    if violations:
        raise sqlite3.IntegrityError(
            f"Version 3 database contains foreign-key violations: {violations!r}"
        )

    for statement in _UNIQUE_LOCATOR_INDEXES:
        connection.execute(statement)
