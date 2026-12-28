"""Validation for exact decimal strings used in scientific records."""

from decimal import Decimal, InvalidOperation


def validate_decimal(value: object, field_name: str, *, nonnegative: bool = False) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a decimal string")
    if not value or value.strip() != value:
        raise ValueError(f"{field_name} must be a non-empty decimal string")
    try:
        number = Decimal(value)
    except InvalidOperation as error:
        raise ValueError(f"{field_name} must be a valid decimal string") from error
    if not number.is_finite():
        raise ValueError(f"{field_name} must be finite")
    if nonnegative and number < 0:
        raise ValueError(f"{field_name} must be non-negative")
    return value
