"""Migration from schema version 2 directly to the current schema."""

import sqlite3

from astrosolver.db.schema import V2_TABLES, V4_TABLES, execute_schema

_V2_COLUMNS = {
    "sources": {"source_id", "citation", "doi", "url", "published_year"},
    "concepts": {"concept_id", "name", "description", "source_id"},
    "synonyms": {"synonym_id", "concept_id", "term", "source_id"},
    "constants": {
        "constant_id",
        "concept_id",
        "primary_source_id",
        "primary_source_page",
        "primary_source_chapter",
        "primary_source_section",
        "name",
        "symbol",
        "value",
        "unit",
        "uncertainty",
    },
    "equations": {
        "equation_id",
        "concept_id",
        "primary_source_id",
        "primary_source_page",
        "primary_source_chapter",
        "primary_source_section",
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
    "equation_sources": {
        "equation_source_id",
        "equation_id",
        "source_id",
        "source_role",
        "page",
        "chapter",
        "section",
    },
    "constant_sources": {
        "constant_source_id",
        "constant_id",
        "source_id",
        "source_role",
        "page",
        "chapter",
        "section",
    },
}

_NEW_COLUMNS = (
    (
        "concepts",
        "category TEXT",
    ),
    (
        "concepts",
        "detailed_explanation TEXT",
    ),
    (
        "concepts",
        "verification_status TEXT NOT NULL DEFAULT 'unverified' "
        "CHECK (verification_status IN "
        "('unverified', 'partially_verified', 'verified'))",
    ),
    ("constants", "constant_type TEXT"),
    ("constants", "description TEXT"),
    ("constants", "applicability_notes TEXT"),
    (
        "constants",
        "precision_status TEXT NOT NULL DEFAULT 'unverified' "
        "CHECK (precision_status IN "
        "('unverified', 'exact', 'measured', 'approximate'))",
    ),
    ("equations", "category TEXT"),
    ("equations", "expression TEXT"),
    ("equations", "assumptions TEXT"),
    ("equations", "validity_conditions TEXT"),
    (
        "equations",
        "verification_status TEXT NOT NULL DEFAULT 'unverified' "
        "CHECK (verification_status IN "
        "('unverified', 'partially_verified', 'verified'))",
    ),
    ("variables", "definition TEXT"),
    ("variables", "physical_dimension TEXT"),
    ("variables", "role TEXT NOT NULL DEFAULT 'input'"),
    (
        "variables",
        "can_be_unknown INTEGER NOT NULL DEFAULT 1 "
        "CHECK (can_be_unknown IN (0, 1))",
    ),
)


def migrate_v2_to_v4(connection: sqlite3.Connection) -> None:
    """Extend the existing v2 schema without rewriting its existing records."""
    rows = connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' "
        "AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    existing_tables = {row[0] for row in rows}
    if not V2_TABLES.issubset(existing_tables):
        raise RuntimeError("Version 2 database is missing required tables")

    unexpected_tables = existing_tables & (V4_TABLES - V2_TABLES)
    if unexpected_tables:
        raise RuntimeError(
            "Version 2 database contains unversioned object tables: "
            + ", ".join(sorted(unexpected_tables))
        )

    new_schema_names = tuple(
        sorted(
            (V4_TABLES - V2_TABLES)
            | {
                "idx_object_aliases_alias",
                "idx_object_relationships_source_object",
                "idx_object_relationships_target_object",
                "idx_object_measurements_object_property",
                "idx_object_measurements_source_id",
                "idx_object_sources_source_id",
                "idx_object_concepts_concept_id",
                "idx_object_equations_equation_id",
                "idx_concept_sources_source_id",
                "idx_concept_relationships_related_concept_id",
                "idx_calibrations_equation_id",
                "idx_calibrations_source_id",
                "uq_object_source_locator",
                "uq_concept_source_locator",
            }
        )
    )
    placeholders = ", ".join("?" for _ in new_schema_names)
    conflicts = connection.execute(
        f"SELECT type, name FROM sqlite_master WHERE name IN ({placeholders})",
        new_schema_names,
    ).fetchall()
    if conflicts:
        raise RuntimeError(
            "Version 2 database contains conflicting schema objects: "
            + ", ".join(sorted(name for _, name in conflicts))
        )

    for table, expected_columns in _V2_COLUMNS.items():
        columns = {
            row[1] for row in connection.execute(f"PRAGMA table_info({table})")
        }
        if columns != expected_columns:
            raise RuntimeError(
                f"Version 2 table {table!r} has an unsupported column layout"
            )

    violations = connection.execute("PRAGMA foreign_key_check").fetchall()
    if violations:
        raise sqlite3.IntegrityError(
            f"Version 2 database contains foreign-key violations: {violations!r}"
        )

    for table, definition in _NEW_COLUMNS:
        connection.execute(f"ALTER TABLE {table} ADD COLUMN {definition}")

    execute_schema(connection)
