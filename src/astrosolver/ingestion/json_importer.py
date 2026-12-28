"""Validated, transactional JSON record import."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import json
import sqlite3
from typing import Any

from astrosolver.db.repository import Repository
from astrosolver.db.schema import V4_TABLES
from astrosolver.validation.record_validator import validate_record

_IDEMPOTENCY_KEYS = {
    "sources": ("citation",),
    "concepts": ("name",),
    "synonyms": ("concept_id", "term"),
    "constants": ("concept_id", "symbol"),
    "equations": ("concept_id", "name"),
    "variables": ("equation_id", "symbol"),
    "equation_sources": (
        "equation_id", "source_id", "source_role", "page", "chapter", "section"
    ),
    "constant_sources": (
        "constant_id", "source_id", "source_role", "page", "chapter", "section"
    ),
    "astronomical_objects": ("primary_name",),
    "object_aliases": ("object_id", "alias"),
    "object_relationships": (
        "source_object_id", "target_object_id", "relationship_type", "source_id"
    ),
    "object_measurements": (
        "object_id",
        "property_name",
        "value",
        "unit",
        "source_id",
        "source_page",
        "source_chapter",
        "source_section",
    ),
    "object_sources": (
        "object_id", "source_id", "source_role", "page", "chapter", "section"
    ),
    "object_concepts": ("object_id", "concept_id", "relationship_type"),
    "object_equations": ("object_id", "equation_id", "relationship_type"),
    "concept_sources": (
        "concept_id", "source_id", "source_role", "page", "chapter", "section"
    ),
    "concept_relationships": (
        "concept_id", "related_concept_id", "relationship_type", "source_id"
    ),
    "calibrations": ("name", "source_id"),
}
_TABLE_ORDER = (
    "sources",
    "concepts",
    "synonyms",
    "constants",
    "equations",
    "variables",
    "equation_sources",
    "constant_sources",
    "astronomical_objects",
    "object_aliases",
    "object_relationships",
    "object_measurements",
    "object_sources",
    "object_concepts",
    "object_equations",
    "concept_sources",
    "concept_relationships",
    "calibrations",
)


@dataclass(frozen=True)
class ImportReport:
    inserted: dict[str, int]
    skipped_duplicates: tuple[str, ...]
    invalid_records: tuple[str, ...]
    rolled_back: bool


class _AbortImport(Exception):
    pass


def import_json(
    connection: sqlite3.Connection,
    payload: str | bytes | Mapping[str, object] | Sequence[object],
    *,
    table: str | None = None,
) -> ImportReport:
    """Import one table or a table-to-records JSON bundle atomically."""
    try:
        parsed = (
            json.loads(
                payload,
                parse_float=str,
                parse_constant=_reject_json_constant,
            )
            if isinstance(payload, (str, bytes))
            else payload
        )
    except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as error:
        return ImportReport({}, (), (str(error),), True)

    if table is not None:
        records = parsed if isinstance(parsed, list) else [parsed]
        if not all(isinstance(record, Mapping) for record in records):
            return ImportReport({}, (), ("JSON records must be objects",), True)
        return import_records(connection, table, records)

    if not isinstance(parsed, Mapping):
        return ImportReport(
            {}, (), ("JSON bundle must map table names to record lists",), True
        )
    tables: dict[str, list[Mapping[str, object]]] = {}
    for table_name, records in parsed.items():
        if not isinstance(records, list) or not all(
            isinstance(record, Mapping) for record in records
        ):
            return ImportReport(
                {}, (), (f"{table_name}: expected a list of record objects",), True
            )
        tables[table_name] = records
    return import_tables(connection, tables)


def import_records(
    connection: sqlite3.Connection,
    table: str,
    records: Sequence[Mapping[str, object]],
) -> ImportReport:
    return import_tables(connection, {table: list(records)})


def import_tables(
    connection: sqlite3.Connection,
    tables: Mapping[str, Sequence[Mapping[str, object]]],
) -> ImportReport:
    inserted: dict[str, int] = {}
    skipped: list[str] = []
    try:
        repository = Repository(connection)
        with repository.transaction():
            ordered_tables = [
                name for name in _TABLE_ORDER if name in tables
            ] + [name for name in tables if name not in _TABLE_ORDER]
            for table in ordered_tables:
                if table not in V4_TABLES:
                    raise _AbortImport(f"unsupported table {table!r}")
                for row_number, raw_record in enumerate(tables[table], start=1):
                    if not isinstance(raw_record, Mapping):
                        raise _AbortImport(
                            f"{table}[{row_number}]: record must be an object"
                        )
                    record = _resolve_references(connection, table, raw_record)
                    record = _normalize_record(table, record)
                    nested_variables = record.get("variables")
                    errors = validate_record(connection, table, record)
                    if errors:
                        raise _AbortImport(
                            f"{table}[{row_number}]: {'; '.join(errors)}"
                        )

                    insert_record = {
                        key: value for key, value in record.items()
                        if key != "variables"
                    }
                    existing = _find_existing(connection, table, insert_record)
                    if existing is not None:
                        if _same_record(
                            connection,
                            table,
                            existing,
                            insert_record,
                        ):
                            if nested_variables is not None and not (
                                table == "equations"
                                and isinstance(nested_variables, list)
                                and _nested_variables_match(
                                    connection,
                                    existing["equation_id"],
                                    nested_variables,
                                )
                            ):
                                raise _AbortImport(
                                    f"{table}[{row_number}]: nested variables "
                                    "conflict with existing equation contents"
                                )
                            skipped.append(f"{table}[{row_number}]")
                            continue
                        raise _AbortImport(
                            f"{table}[{row_number}]: conflicts with an existing "
                            "record using the same stable key"
                        )

                    new_id = _insert_record(connection, table, insert_record)
                    inserted[table] = inserted.get(table, 0) + 1
                    if nested_variables is not None:
                        if table != "equations" or not isinstance(
                            nested_variables, list
                        ):
                            raise _AbortImport(
                                f"{table}[{row_number}]: variables must be a list"
                            )
                        for variable_number, variable in enumerate(
                            nested_variables, start=1
                        ):
                            if not isinstance(variable, Mapping):
                                raise _AbortImport(
                                    f"{table}[{row_number}].variables"
                                    f"[{variable_number}]: expected an object"
                                )
                            variable_record = dict(variable)
                            variable_record["equation_id"] = new_id
                            variable_record = _resolve_references(
                                connection,
                                "variables",
                                variable_record,
                            )
                            variable_errors = validate_record(
                                connection, "variables", variable_record
                            )
                            if variable_errors:
                                raise _AbortImport(
                                    f"{table}[{row_number}].variables"
                                    f"[{variable_number}]: "
                                    + "; ".join(variable_errors)
                                )
                            _insert_record(connection, "variables", variable_record)
                            inserted["variables"] = inserted.get("variables", 0) + 1
    except _AbortImport as error:
        return ImportReport({}, tuple(skipped), (str(error),), True)
    except sqlite3.IntegrityError as error:
        return ImportReport(
            {},
            tuple(skipped),
            (f"database constraint rejected import: {error}",),
            True,
        )
    return ImportReport(inserted, tuple(skipped), (), False)


def _insert_record(
    connection: sqlite3.Connection,
    table: str,
    record: Mapping[str, object],
) -> int:
    columns = tuple(record)
    quoted_columns = ", ".join(f'"{column}"' for column in columns)
    placeholders = ", ".join("?" for _ in columns)
    cursor = connection.execute(
        f'INSERT INTO "{table}" ({quoted_columns}) VALUES ({placeholders})',
        tuple(record[column] for column in columns),
    )
    if cursor.lastrowid is None:
        raise sqlite3.DatabaseError(f"SQLite returned no ID for {table}")
    return cursor.lastrowid


def _normalize_record(
    table: str,
    source: Mapping[str, object],
) -> dict[str, object]:
    record = dict(source)
    if table == "equations":
        for field in ("assumptions", "validity_conditions"):
            value = record.get(field)
            if isinstance(value, (list, dict)):
                record[field] = json.dumps(
                    value,
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
    if table == "calibrations":
        coefficients = record.get("coefficients_json")
        if isinstance(coefficients, (list, dict)):
            record["coefficients_json"] = json.dumps(
                coefficients,
                ensure_ascii=False,
                separators=(",", ":"),
            )
    return record


def _find_existing(
    connection: sqlite3.Connection,
    table: str,
    record: Mapping[str, object],
) -> dict[str, Any] | None:
    key = _IDEMPOTENCY_KEYS.get(table)
    if key is None:
        return None
    defaults = {
        metadata[1]: metadata[4]
        for metadata in connection.execute(f"PRAGMA table_info({table})")
    }
    key_values = []
    for column in key:
        if column in record:
            key_values.append(record[column])
            continue
        default = _default_value(defaults[column])
        if default is _UNCOMPARABLE_DEFAULT:
            return None
        key_values.append(default)
    where = " AND ".join(f'"{column}" IS ?' for column in key)
    cursor = connection.execute(
        f'SELECT * FROM "{table}" WHERE {where}',
        tuple(key_values),
    )
    row = cursor.fetchone()
    if row is None:
        return None
    return dict(zip((column[0] for column in cursor.description or ()), row))


def _same_record(
    connection: sqlite3.Connection,
    table: str,
    existing: Mapping[str, object],
    record: Mapping[str, object],
) -> bool:
    for metadata in connection.execute(f"PRAGMA table_info({table})"):
        column = metadata[1]
        if metadata[5] == 1:
            if column in record and existing.get(column) != record[column]:
                return False
            continue
        if column in {"created_at", "updated_at"}:
            continue
        expected = record.get(column, _default_value(metadata[4]))
        if expected is _UNCOMPARABLE_DEFAULT:
            continue
        if existing.get(column) != expected:
            return False
    return True


def _nested_variables_match(
    connection: sqlite3.Connection,
    equation_id: object,
    variables: Sequence[object],
) -> bool:
    for variable in variables:
        if not isinstance(variable, Mapping):
            return False
        record = dict(variable)
        record["equation_id"] = equation_id
        record = _resolve_references(connection, "variables", record)
        if validate_record(connection, "variables", record):
            return False
        existing = _find_existing(connection, "variables", record)
        if existing is None or not _same_record(
            connection,
            "variables",
            existing,
            record,
        ):
            return False
    return True


_UNCOMPARABLE_DEFAULT = object()


def _default_value(default: str | None) -> object:
    if default is None:
        return None
    if default == "CURRENT_TIMESTAMP":
        return _UNCOMPARABLE_DEFAULT
    if len(default) >= 2 and default[0] == "'" and default[-1] == "'":
        return default[1:-1].replace("''", "'")
    try:
        return int(default)
    except ValueError:
        try:
            return float(default)
        except ValueError:
            return _UNCOMPARABLE_DEFAULT


def _resolve_references(
    connection: sqlite3.Connection,
    table: str,
    source: Mapping[str, object],
) -> dict[str, object]:
    record = dict(source)
    if table == "object_measurements":
        if "method" in record:
            method = record.pop("method")
            existing_method = record.get("measurement_method")
            if existing_method is not None and existing_method != method:
                raise _AbortImport(
                    "object_measurements: conflicting method and "
                    "measurement_method values"
                )
            record["measurement_method"] = method
        source_reference = record.get("source_id")
        if isinstance(source_reference, str):
            if "source_citation" in record:
                raise _AbortImport(
                    "object_measurements: specify source_id or "
                    "source_citation, not both"
                )
            matches = connection.execute(
                "SELECT source_id FROM sources WHERE citation = ? COLLATE NOCASE",
                (source_reference,),
            ).fetchall()
            if len(matches) != 1:
                qualifier = "missing" if not matches else "ambiguous"
                raise _AbortImport(
                    "object_measurements: "
                    f"{qualifier} source citation {source_reference!r}"
                )
            record["source_id"] = matches[0][0]
    rules = {
        "source_citation": ("source_id", "sources", "citation"),
        "primary_source_citation": ("primary_source_id", "sources", "citation"),
        "concept_name": ("concept_id", "concepts", "name"),
        "object_name": ("object_id", "astronomical_objects", "primary_name"),
        "source_object_name": (
            "source_object_id",
            "astronomical_objects",
            "primary_name",
        ),
        "target_object_name": (
            "target_object_id",
            "astronomical_objects",
            "primary_name",
        ),
        "related_concept_name": (
            "related_concept_id",
            "concepts",
            "name",
        ),
        "equation_name": ("equation_id", "equations", "name"),
        "constant_symbol": ("constant_id", "constants", "symbol"),
    }
    for natural_name, (foreign_key, target_table, target_column) in rules.items():
        if natural_name not in record or foreign_key in record:
            continue
        natural_value = record.pop(natural_name)
        collation = (
            "BINARY"
            if target_table == "constants" and target_column == "symbol"
            else "NOCASE"
        )
        rows = connection.execute(
            f'SELECT rowid FROM "{target_table}" '
            f'WHERE "{target_column}" = ? COLLATE {collation}',
            (natural_value,),
        ).fetchall()
        if len(rows) != 1:
            qualifier = "missing" if not rows else "ambiguous"
            raise _AbortImport(
                f"{table}: {qualifier} reference {natural_name}={natural_value!r}"
            )
        record[foreign_key] = rows[0][0]
    return record


def _reject_json_constant(value: str) -> object:
    raise ValueError(f"{value} is not a valid JSON number")
