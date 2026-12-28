"""Central Pint registry and unit validation for scientific calculations."""

from decimal import Decimal, InvalidOperation
from typing import Any

import pint
import sympy as sp

from astrosolver.math_engine.expression_parser import EquationDefinition
from astrosolver.units import unit_registry


def parse_quantity(value: str, unit: str) -> pint.Quantity:
    if not isinstance(value, str):
        raise TypeError("quantity value must be provided as a decimal string")
    try:
        magnitude = Decimal(value)
    except InvalidOperation as error:
        raise ValueError("quantity value must be a valid decimal string") from error
    if not magnitude.is_finite():
        raise ValueError("quantity value must be finite")
    try:
        parsed_unit = unit_registry.parse_units(unit)
    except (pint.errors.UndefinedUnitError, ValueError) as error:
        raise ValueError(f"invalid unit {unit!r}") from error
    return unit_registry.Quantity(magnitude, parsed_unit)


def convert_quantity(
    quantity: pint.Quantity,
    target_unit: str,
) -> pint.Quantity:
    try:
        return quantity.to(target_unit)
    except pint.errors.DimensionalityError as error:
        raise ValueError(
            f"cannot convert {quantity.units} to incompatible unit {target_unit}"
        ) from error


def convert(value: str, from_unit: str, to_unit: str) -> str:
    """Convert a decimal-string measurement without converting through float."""
    quantity = parse_quantity(value, from_unit)
    converted = convert_quantity(quantity, to_unit)
    magnitude = converted.magnitude
    if isinstance(magnitude, Decimal):
        return format(magnitude, "f")
    return str(magnitude)


def check_compatible_units(
    quantity_a: pint.Quantity,
    quantity_b: pint.Quantity,
) -> bool:
    try:
        quantity_a.to(quantity_b.units)
    except pint.errors.DimensionalityError:
        return False
    return True


def validate_equation_dimensions(equation: EquationDefinition) -> pint.Quantity:
    units = {
        symbol: _quantity_for_variable(variable)
        for symbol, variable in equation.variable_map.items()
    }
    return _unit_of_expression(equation.expression, units)


def unit_of_expression(
    equation: EquationDefinition,
    expression: sp.Expr,
) -> pint.Quantity:
    units = {
        symbol: _quantity_for_variable(variable)
        for symbol, variable in equation.variable_map.items()
    }
    return _unit_of_expression(expression, units)


def _quantity_for_variable(variable: Any) -> pint.Quantity:
    unit = variable.constant_unit or variable.unit
    if unit is None:
        raise ValueError(f"variable {variable.symbol!r} has no unit")
    return unit_registry.Quantity(1, unit_registry.parse_units(unit))


def _unit_of_expression(
    expression: sp.Expr,
    variable_units: dict[str, pint.Quantity],
) -> pint.Quantity:
    if expression.is_Symbol:
        if expression.name in {"pi", "E"}:
            return unit_registry.Quantity(1, unit_registry.dimensionless)
        if expression.name not in variable_units:
            raise ValueError(f"no unit declared for {expression.name!r}")
        return variable_units[expression.name]
    if expression.is_number:
        return unit_registry.Quantity(1, unit_registry.dimensionless)
    if expression.is_Add:
        terms = [
            _unit_of_expression(term, variable_units)
            for term in expression.as_ordered_terms()
        ]
        nonzero_terms = [
            (term, quantity)
            for term, quantity in zip(expression.as_ordered_terms(), terms)
            if term != 0
        ]
        if not nonzero_terms:
            return unit_registry.Quantity(1, unit_registry.dimensionless)
        result = nonzero_terms[0][1]
        for _, quantity in nonzero_terms[1:]:
            try:
                result + quantity
            except pint.errors.DimensionalityError as error:
                raise ValueError(
                    "equation adds terms with incompatible dimensions"
                ) from error
        return result
    if expression.is_Mul:
        result = unit_registry.Quantity(1, unit_registry.dimensionless)
        for factor in expression.as_ordered_factors():
            result *= _unit_of_expression(factor, variable_units)
        return result
    if expression.is_Pow:
        base, power = expression.as_base_exp()
        if not power.is_number:
            raise ValueError("unit validation requires numeric exponents")
        return _unit_of_expression(base, variable_units) ** float(power)
    if expression.func in {sp.log, sp.sin, sp.cos, sp.tan, sp.exp}:
        arguments = expression.args
        if expression.func is sp.log and len(arguments) == 2:
            argument, base = arguments
            if not base.is_number:
                raise ValueError("logarithm base must be a number")
        else:
            argument = arguments[0]
        quantity = _unit_of_expression(argument, variable_units)
        if not quantity.dimensionless:
            raise ValueError(
                f"{expression.func.__name__} requires a dimensionless argument"
            )
        return unit_registry.Quantity(1, unit_registry.dimensionless)
    if expression.func is sp.Abs:
        return _unit_of_expression(expression.args[0], variable_units)
    raise ValueError(f"cannot validate dimensions for {expression.func}")
