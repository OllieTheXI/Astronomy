"""SQLite connection setup."""

import sqlite3
from collections.abc import Callable
from pathlib import Path

from astrosolver.db.migrations.v1_to_v2 import (
    LEGACY_TABLES,
    migrate_v1_to_v2,
)
from astrosolver.db.migrations.v2_to_v4 import migrate_v2_to_v4
from astrosolver.db.migrations.v3_to_v4 import migrate_v3_to_v4
from astrosolver.db.migrations.v4_to_v5 import migrate_v4_to_v5
from astrosolver.db.migrations.v5_to_v6 import migrate_v5_to_v6
from astrosolver.db.schema import SCHEMA_VERSION, V6_TABLES, execute_schema


def connect(database: str | Path = "astrosolver.db") -> sqlite3.Connection:
    """Open a SQLite database connection with foreign keys enabled."""
    connection = sqlite3.connect(database)
    connection.execute("PRAGMA foreign_keys = ON")
    if connection.execute("PRAGMA foreign_keys").fetchone() != (1,):
        connection.close()
        raise sqlite3.DatabaseError("SQLite foreign-key support is unavailable")
    return connection


def initialize(connection: sqlite3.Connection) -> None:
    """Create or safely migrate the database to the current schema version."""
    if connection.in_transaction:
        raise sqlite3.OperationalError(
            "initialize() requires a connection with no active transaction"
        )

    connection.execute("PRAGMA foreign_keys = ON")
    if connection.execute("PRAGMA foreign_keys").fetchone() != (1,):
        raise sqlite3.DatabaseError("SQLite foreign-key support is unavailable")

    version = connection.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        raise RuntimeError(
            f"Database schema version {version} is newer than supported "
            f"version {SCHEMA_VERSION}"
        )

    if version == SCHEMA_VERSION:
        _validate_current_schema(connection)
        return

    if version == 1:
        def migrate_legacy() -> None:
            migrate_v1_to_v2(connection)
            migrate_v4_to_v5(connection)
            migrate_v5_to_v6(connection)

        _run_transaction(connection, migrate_legacy)
        return

    if version == 2:
        def migrate_v2() -> None:
            migrate_v2_to_v4(connection)
            migrate_v4_to_v5(connection)
            migrate_v5_to_v6(connection)

        _run_transaction(connection, migrate_v2)
        return

    if version == 3:
        def migrate_v3() -> None:
            migrate_v3_to_v4(connection)
            migrate_v4_to_v5(connection)
            migrate_v5_to_v6(connection)

        _run_transaction(connection, migrate_v3)
        return

    if version == 4:
        def migrate_v4() -> None:
            migrate_v4_to_v5(connection)
            migrate_v5_to_v6(connection)

        _run_transaction(connection, migrate_v4)
        return

    if version == 5:
        _run_transaction(
            connection,
            lambda: migrate_v5_to_v6(connection),
        )
        return

    existing_tables = _application_tables(connection)
    if not existing_tables:
        def initialize_new() -> None:
            execute_schema(connection)
            migrate_v4_to_v5(connection)
            migrate_v5_to_v6(connection)

        _run_transaction(connection, initialize_new)
        return

    if existing_tables == LEGACY_TABLES:
        def migrate_unversioned() -> None:
            migrate_v1_to_v2(connection)
            migrate_v4_to_v5(connection)
            migrate_v5_to_v6(connection)

        _run_transaction(connection, migrate_unversioned)
        return

    raise RuntimeError(
        "Unversioned database has an incomplete or unsupported AstroSolver schema"
    )


def _run_transaction(
    connection: sqlite3.Connection, operation: Callable[[], None]
) -> None:
    connection.execute("BEGIN IMMEDIATE")
    try:
        operation()
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise sqlite3.IntegrityError(
                f"Foreign-key violations after migration: {violations!r}"
            )
        connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        connection.execute("COMMIT")
    finally:
        if connection.in_transaction:
            connection.execute("ROLLBACK")


def _application_tables(connection: sqlite3.Connection) -> set[str]:
    known_tables = tuple(V6_TABLES)
    placeholders = ", ".join("?" for _ in known_tables)
    rows = connection.execute(
        f"SELECT name FROM sqlite_master WHERE type = 'table' "
        f"AND name IN ({placeholders})",
        known_tables,
    )
    return {row[0] for row in rows}


def _validate_current_schema(connection: sqlite3.Connection) -> None:
    missing = V6_TABLES - _application_tables(connection)
    if missing:
        raise RuntimeError(
            f"Database is marked version {SCHEMA_VERSION} but is missing "
            f"tables: {', '.join(sorted(missing))}"
        )
    required_indexes = {
        "object_sources": "uq_object_source_locator",
        "concept_sources": "uq_concept_source_locator",
    }
    invalid_indexes = {
        index_name
        for table, index_name in required_indexes.items()
        if not any(
            row[1] == index_name and row[2] == 1
            for row in connection.execute(f"PRAGMA index_list({table})")
        )
    }
    if invalid_indexes:
        raise RuntimeError(
            f"Database is marked version {SCHEMA_VERSION} but has missing or "
            f"non-unique indexes: {', '.join(sorted(invalid_indexes))}"
        )
    fts_table = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = ? AND name = ?",
        ("table", "source_page_fts"),
    ).fetchone()
    if fts_table is not None:
        required_triggers = {
            "source_pages_ai",
            "source_pages_ad",
            "source_pages_au",
        }
        trigger_rows = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = ? "
            "AND name IN (?, ?, ?)",
            ("trigger", *sorted(required_triggers)),
        ).fetchall()
        missing_triggers = required_triggers - {row[0] for row in trigger_rows}
        if missing_triggers:
            raise RuntimeError(
                "Database has an incomplete source FTS index; missing "
                f"triggers: {', '.join(sorted(missing_triggers))}"
            )
    required_source_indexes = {
        "source_documents": "idx_source_documents_source_id",
        "source_pages": "idx_source_pages_document_page",
    }
    missing_source_indexes = {
        index_name
        for table, index_name in required_source_indexes.items()
        if not any(
            row[1] == index_name
            for row in connection.execute(f"PRAGMA index_list({table})")
        )
    }
    if missing_source_indexes:
        raise RuntimeError(
            "Database is marked version "
            f"{SCHEMA_VERSION} but has missing indexes: "
            f"{', '.join(sorted(missing_source_indexes))}"
        )
    measurement_columns = {
        row[1]
        for row in connection.execute("PRAGMA table_info(object_measurements)")
    }
    required_measurement_columns = {
        "uncertainty_plus",
        "uncertainty_minus",
        "band",
        "epoch",
    }
    missing_measurement_columns = required_measurement_columns - measurement_columns
    if missing_measurement_columns:
        raise RuntimeError(
            "Database is marked version "
            f"{SCHEMA_VERSION} but object_measurements is missing columns: "
            f"{', '.join(sorted(missing_measurement_columns))}"
        )
