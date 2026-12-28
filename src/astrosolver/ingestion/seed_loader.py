"""Idempotent, transactional loading of offline JSON seed files."""

from dataclasses import dataclass
import json
from pathlib import Path
import sqlite3
from typing import Any

from astrosolver.db.repository import Repository
from astrosolver.db.schema import V4_TABLES
from astrosolver.ingestion.json_importer import ImportReport, import_tables

_SEED_FILE_TABLES = (
    "sources",
    "concepts",
    "synonyms",
    "constants",
    "equations",
    "equation_sources",
    "constant_sources",
    "astronomical_objects",
    "object_aliases",
    "object_relationships",
    "measurements",
    "object_sources",
    "object_concepts",
    "object_equations",
    "concept_sources",
    "concept_relationships",
    "calibrations",
)


@dataclass(frozen=True)
class SeedLoadReport:
    inserted: dict[str, int]
    skipped_duplicates: tuple[str, ...]
    invalid_records: tuple[str, ...]
    rolled_back: bool


class _SeedLoadFailure(Exception):
    def __init__(self, report: ImportReport) -> None:
        self.report = report


def load_seed_directory(
    connection: sqlite3.Connection,
    directory: str | Path,
) -> SeedLoadReport:
    """Load existing files from a seed directory in dependency order."""
    seed_directory = Path(directory)
    if not seed_directory.is_dir():
        raise FileNotFoundError(f"seed directory does not exist: {seed_directory}")

    tables: dict[str, list[dict[str, Any]]] = {}
    try:
        for file_table in _SEED_FILE_TABLES:
            path = seed_directory / f"{file_table}.json"
            if not path.exists():
                continue
            table = (
                "object_measurements"
                if file_table == "measurements"
                else file_table
            )
            if table not in V4_TABLES:
                raise ValueError(f"unsupported seed file {path.name!r}")
            parsed = json.loads(
                path.read_text(encoding="utf-8"),
                parse_float=str,
                parse_constant=_reject_json_constant,
            )
            if not isinstance(parsed, list) or not all(
                isinstance(record, dict) for record in parsed
            ):
                raise ValueError(f"{path.name} must contain a JSON array of objects")
            tables[table] = parsed
    except (OSError, json.JSONDecodeError, ValueError) as error:
        return SeedLoadReport({}, (), (str(error),), True)

    inserted: dict[str, int] = {}
    skipped: list[str] = []
    try:
        with Repository(connection).transaction():
            report = import_tables(connection, tables)
            if report.rolled_back:
                raise _SeedLoadFailure(report)
            inserted.update(report.inserted)
            skipped.extend(report.skipped_duplicates)
    except _SeedLoadFailure as error:
        return SeedLoadReport(
            {},
            error.report.skipped_duplicates,
            error.report.invalid_records,
            True,
        )
    return SeedLoadReport(inserted, tuple(skipped), (), False)


def _reject_json_constant(value: str) -> object:
    raise ValueError(f"{value} is not a valid JSON number")
