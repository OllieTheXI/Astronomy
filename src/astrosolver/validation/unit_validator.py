"""Validation of Pint-compatible unit expressions."""

import pint

from astrosolver.units import unit_registry


def validate_unit(unit: object, field_name: str = "unit") -> str:
    if not isinstance(unit, str) or not unit.strip():
        raise ValueError(f"{field_name} must be a non-empty unit string")
    if unit.strip() != unit:
        raise ValueError(f"{field_name} must not contain surrounding whitespace")
    try:
        unit_registry.parse_units(unit)
    except (pint.errors.UndefinedUnitError, ValueError) as error:
        raise ValueError(f"{field_name} is not a valid Pint unit") from error
    return unit
