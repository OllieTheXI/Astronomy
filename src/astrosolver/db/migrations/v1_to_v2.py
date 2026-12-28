"""Migration from the original unversioned/version 1 database schema."""

from decimal import Decimal, InvalidOperation
import math
import sqlite3

from astrosolver.db.schema import execute_schema

LEGACY_TABLES = frozenset(
    {"sources", "concepts", "synonyms", "constants", "equations", "variables"}
)

_LEGACY_COLUMNS = {
    "sources": {"source_id", "citation", "doi", "url", "published_year"},
    "concepts": {"concept_id", "name", "description", "source_id"},
    "synonyms": {"synonym_id", "concept_id", "term", "source_id"},
    "constants": {
        "constant_id",
        "concept_id",
        "source_id",
        "name",
        "symbol",
        "value",
        "unit",
        "uncertainty",
    },
    "equations": {
        "equation_id",
        "concept_id",
        "source_id",
        "name",
        "formula",
        "description",
    },
    "variables": {
        "variable_id",
        "equation_id",
        "constant_id",
        "symbol",
        "name",
        "description",
        "unit",
    },
}
_REBUILT_TABLES = {"concepts", "synonyms", "constants", "equations", "variables"}
_KNOWN_INDEXES = {
    "idx_concepts_source_id",
    "idx_synonyms_source_id",
    "idx_constants_concept_id",
    "idx_equations_concept_id",
    "idx_variables_constant_id",
}
_LEGACY_NAMES = {
    table: f"astrosolver_v1_{table}" for table in _REBUILT_TABLES
}


def migrate_v1_to_v2(connection: sqlite3.Connection) -> None:
    """Rebuild legacy tables while retaining row IDs and stored information."""
    _validate_legacy_schema(connection)
    row_counts = {
        table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        for table in LEGACY_TABLES
    }

    for table in ("variables", "equations", "constants", "synonyms", "concepts"):
        connection.execute(
            f"ALTER TABLE {table} RENAME TO {_LEGACY_NAMES[table]}"
        )

    execute_schema(connection)
    _copy_concepts(connection)
    _copy_synonyms(connection)
    _copy_constants(connection)
    _copy_equations(connection)
    _copy_variables(connection)

    for table in ("variables", "equations", "constants", "synonyms", "concepts"):
        connection.execute(f"DROP TABLE {_LEGACY_NAMES[table]}")

    execute_schema(connection)
    for table, expected_count in row_counts.items():
        actual_count = connection.execute(
            f"SELECT COUNT(*) FROM {table}"
        ).fetchone()[0]
        if actual_count != expected_count:
            raise sqlite3.IntegrityError(
                f"Migration changed the row count in {table}: "
                f"{expected_count} became {actual_count}"
            )


def _validate_legacy_schema(connection: sqlite3.Connection) -> None:
    rows = connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' "
        "AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    table_names = {row[0] for row in rows}
    if not LEGACY_TABLES.issubset(table_names):
        raise RuntimeError("Version 1 database is missing required tables")

    for table, expected_columns in _LEGACY_COLUMNS.items():
        columns = {
            row[1] for row in connection.execute(f"PRAGMA table_info({table})")
        }
        if columns != expected_columns:
            raise RuntimeError(
                f"Version 1 table {table!r} has an unsupported column layout"
            )

    unexpected_indexes = connection.execute(
        "SELECT name, tbl_name FROM sqlite_master WHERE type = 'index' "
        "AND tbl_name IN (?, ?, ?, ?, ?)",
        tuple(sorted(_REBUILT_TABLES)),
    ).fetchall()
    unexpected_indexes = [
        name
        for name, _ in unexpected_indexes
        if not name.startswith("sqlite_autoindex") and name not in _KNOWN_INDEXES
    ]
    if unexpected_indexes:
        raise RuntimeError(
            "Cannot migrate tables with custom indexes: "
            + ", ".join(sorted(unexpected_indexes))
        )

    triggers = connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'trigger' "
        "AND tbl_name IN (?, ?, ?, ?, ?)",
        tuple(sorted(_REBUILT_TABLES)),
    ).fetchall()
    if triggers:
        raise RuntimeError(
            "Cannot migrate tables with custom triggers: "
            + ", ".join(sorted(row[0] for row in triggers))
        )

    views = connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'view'"
    ).fetchall()
    if views:
        raise RuntimeError(
            "Cannot migrate a legacy database containing views: "
            + ", ".join(sorted(row[0] for row in views))
        )

    violations = connection.execute("PRAGMA foreign_key_check").fetchall()
    if violations:
        raise sqlite3.IntegrityError(
            f"Version 1 database contains foreign-key violations: {violations!r}"
        )


def _copy_concepts(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        INSERT INTO concepts (concept_id, name, description, source_id)
        SELECT concept_id, name, description, source_id
        FROM astrosolver_v1_concepts
        """
    )


def _copy_synonyms(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        INSERT INTO synonyms (synonym_id, concept_id, term, source_id)
        SELECT synonym_id, concept_id, term, source_id
        FROM astrosolver_v1_synonyms
        """
    )


def _copy_constants(connection: sqlite3.Connection) -> None:
    rows = connection.execute(
        "SELECT constant_id, concept_id, source_id, name, symbol, value, "
        "unit, uncertainty FROM astrosolver_v1_constants"
    )
    for row in rows:
        (
            constant_id,
            concept_id,
            source_id,
            name,
            symbol,
            value,
            unit,
            uncertainty,
        ) = row
        connection.execute(
            "INSERT INTO constants "
            "(constant_id, concept_id, primary_source_id, name, symbol, "
            "value, unit, uncertainty) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                constant_id,
                concept_id,
                source_id,
                name,
                symbol,
                _decimal_text(value, "constant value"),
                unit,
                (
                    None
                    if uncertainty is None
                    else _decimal_text(uncertainty, "constant uncertainty")
                ),
            ),
        )


def _copy_equations(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        INSERT INTO equations
            (equation_id, concept_id, primary_source_id, name, formula,
             description)
        SELECT equation_id, concept_id, source_id, name, formula, description
        FROM astrosolver_v1_equations
        """
    )


def _copy_variables(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        INSERT INTO variables
            (variable_id, equation_id, constant_id, symbol, name, description,
             unit)
        SELECT variable_id, equation_id, constant_id, symbol, name,
               description, unit
        FROM astrosolver_v1_variables
        """
    )


def _decimal_text(value: object, field_name: str) -> str:
    if isinstance(value, bool):
        text = str(int(value))
    elif isinstance(value, int):
        text = str(value)
    elif isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"{field_name} must be a finite decimal value")
        text = repr(value)
    elif isinstance(value, str):
        text = value.strip()
    else:
        raise ValueError(f"{field_name} has unsupported stored type")

    try:
        decimal_value = Decimal(text)
    except InvalidOperation as error:
        raise ValueError(f"{field_name} is not a valid decimal value") from error
    if not decimal_value.is_finite():
        raise ValueError(f"{field_name} must be a finite decimal value")
    return text
