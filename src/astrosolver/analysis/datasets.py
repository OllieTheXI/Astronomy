"""Validated decimal-string datasets for local analysis."""

import csv
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Iterable

from astrosolver.validation.unit_validator import validate_unit


@dataclass(frozen=True)
class DataPoint:
    x: Decimal
    y: Decimal


@dataclass(frozen=True)
class NumericDataset:
    x_name: str
    y_name: str
    x_unit: str
    y_unit: str
    points: tuple[DataPoint, ...]
    source_citation: str


def make_dataset(
    *,
    x_name: str,
    y_name: str,
    x_unit: str,
    y_unit: str,
    rows: Iterable[tuple[str, str]],
    source_citation: str,
) -> NumericDataset:
    for label, value in (
        ("x column name", x_name),
        ("y column name", y_name),
        ("source citation", source_citation),
    ):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{label} must be a non-empty string")
    validate_unit(x_unit)
    validate_unit(y_unit)
    points = tuple(
        DataPoint(
            x=_decimal_string(x_value, "x value"),
            y=_decimal_string(y_value, "y value"),
        )
        for x_value, y_value in rows
    )
    if len(points) < 2:
        raise ValueError("dataset must contain at least two rows")
    return NumericDataset(
        x_name=x_name,
        y_name=y_name,
        x_unit=x_unit,
        y_unit=y_unit,
        points=points,
        source_citation=source_citation.strip(),
    )


def load_numeric_csv(
    path: str | Path,
    *,
    x_column: str,
    y_column: str,
    x_unit: str,
    y_unit: str,
    source_citation: str,
) -> NumericDataset:
    with Path(path).open("r", encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        if reader.fieldnames is None:
            raise ValueError("CSV file must have a header row")
        if len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise ValueError("CSV header contains duplicate column names")
        missing = {x_column, y_column} - set(reader.fieldnames)
        if missing:
            raise ValueError(
                f"CSV is missing required columns: {', '.join(sorted(missing))}"
            )
        rows = []
        for row_number, row in enumerate(reader, start=2):
            if None in row:
                raise ValueError(f"CSV row {row_number} has extra values")
            x_value = row.get(x_column)
            y_value = row.get(y_column)
            if x_value is None or y_value is None:
                raise ValueError(f"CSV row {row_number} has missing columns")
            rows.append((x_value, y_value))
    return make_dataset(
        x_name=x_column,
        y_name=y_column,
        x_unit=x_unit,
        y_unit=y_unit,
        rows=rows,
        source_citation=source_citation,
    )


def _decimal_string(value: str, label: str) -> Decimal:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty decimal string")
    try:
        result = Decimal(value.strip())
    except InvalidOperation as error:
        raise ValueError(f"{label} must be a valid decimal string") from error
    if not result.is_finite():
        raise ValueError(f"{label} must be finite")
    return result
