"""Database-aware validation for imported record dictionaries."""

import json
import sqlite3
from decimal import Decimal, InvalidOperation
from collections.abc import Mapping

from astrosolver.db.schema import V4_TABLES
from astrosolver.validation.decimal_validator import validate_decimal
from astrosolver.validation.equation_validator import validate_expression
from astrosolver.validation.unit_validator import validate_unit

_DECIMAL_FIELDS = {
    "constants": {"value", "uncertainty"},
    "object_measurements": {
        "value",
        "uncertainty",
        "uncertainty_plus",
        "uncertainty_minus",
    },
    "calibrations": {
        "minimum_period",
        "maximum_period",
        "uncertainty",
        "uncertainty_plus",
        "uncertainty_minus",
    },
    "astronomical_objects": {
        "ra",
        "dec",
        "distance_value",
        "distance_uncertainty",
        "apparent_magnitude",
        "absolute_magnitude",
        "redshift",
        "angular_size",
        "physical_size",
    },
}
_NONNEGATIVE_FIELDS = {
    "uncertainty",
    "distance_uncertainty",
    "minimum_period",
    "maximum_period",
}


def validate_record(
    connection: sqlite3.Connection,
    table: str,
    record: Mapping[str, object],
) -> list[str]:
    if table not in V4_TABLES:
        return [f"unsupported table {table!r}"]
    if not isinstance(record, Mapping):
        return ["record must be a JSON object"]

    columns = {
        row[1]: row
        for row in connection.execute(f"PRAGMA table_info({table})").fetchall()
    }
    allowed = set(columns)
    if table == "equations":
        allowed.add("variables")
    errors = [f"unknown field {name!r}" for name in record if name not in allowed]
    for name, value in record.items():
        if name == "variables" and table == "equations":
            if not isinstance(value, list):
                errors.append("variables must be a list")
        elif isinstance(value, (Mapping, list)):
            errors.append(f"{name} must be a scalar field value")

    for name, metadata in columns.items():
        not_null = metadata[3] == 1
        has_default = metadata[4] is not None
        is_primary_key = metadata[5] == 1
        if (
            not_null
            and not has_default
            and not is_primary_key
            and (name not in record or record[name] is None)
        ):
            errors.append(f"missing required field {name!r}")

    for name in _DECIMAL_FIELDS.get(table, set()):
        value = record.get(name)
        if value is not None:
            try:
                validate_decimal(
                    value,
                    name,
                    nonnegative=name in _NONNEGATIVE_FIELDS,
                )
            except ValueError as error:
                errors.append(str(error))

    if table == "astronomical_objects":
        ra = record.get("ra")
        dec = record.get("dec")
        if isinstance(ra, str):
            try:
                number = Decimal(ra)
            except InvalidOperation:
                pass
            else:
                if number.is_finite() and (number < 0 or number >= 360):
                    errors.append("ra must be in the range [0, 360) degrees")
        if isinstance(dec, str):
            try:
                number = Decimal(dec)
            except InvalidOperation:
                pass
            else:
                if number.is_finite() and (number < -90 or number > 90):
                    errors.append("dec must be in the range [-90, 90] degrees")

    for name, value in record.items():
        if name.endswith("_unit") or name == "unit":
            if value is not None:
                try:
                    validate_unit(value, name)
                except ValueError as error:
                    errors.append(str(error))

    if table == "equations" and record.get("expression") is not None:
        variables = record.get("variables")
        if not isinstance(variables, list):
            errors.append("equation expression requires a variables list")
        else:
            symbols = {
                item.get("symbol")
                for item in variables
                if isinstance(item, Mapping)
                and isinstance(item.get("symbol"), str)
            }
            try:
                validate_expression(record["expression"], symbols)
            except ValueError as error:
                errors.append(str(error))
            for index, variable in enumerate(variables):
                if not isinstance(variable, Mapping):
                    errors.append(f"variables[{index}] must be an object")

    if table == "calibrations":
        coefficients = record.get("coefficients_json")
        if isinstance(coefficients, str):
            try:
                json.loads(
                    coefficients,
                    parse_float=str,
                    parse_constant=_reject_json_constant,
                )
            except json.JSONDecodeError:
                errors.append("coefficients_json must contain valid JSON")
            except ValueError:
                errors.append("coefficients_json must contain valid JSON")
    return errors


def _reject_json_constant(value: str) -> object:
    raise ValueError(f"{value} is not a valid JSON number")
