"""Unit-aware calculation workflow backed by the restricted SymPy engine."""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

import pint
import sympy as sp

from astrosolver.math_engine.equation_solver import solve_for_variable
from astrosolver.math_engine.expression_parser import EquationDefinition
from astrosolver.math_engine.precision import (
    SignificantFigureInfo,
    precision_for_inputs,
    round_to_significant_figures,
)
from astrosolver.math_engine.unit_engine import (
    convert_quantity,
    parse_quantity,
    unit_registry,
    unit_of_expression,
    validate_equation_dimensions,
)

_SOLAR_MASS_WARNING = (
    "Solar-mass inputs use the approximate conversion 1.98841e30 kg; "
    "its CODATA-derived uncertainty is not propagated through this calculation."
)
_SOLAR_MASS_CITATIONS = (
    "Prša et al., IAU 2015 Resolution B3: Recommended nominal conversion "
    "constants for selected solar and planetary properties",
    "NIST, CODATA Recommended Values of the Fundamental Physical Constants: 2022",
)


@dataclass(frozen=True)
class CalculationResult:
    equation_id: int
    equation_name: str
    verification_status: str
    target_symbol: str
    target_variable_name: str
    known_values: dict[str, str]
    original_units: dict[str, str]
    converted_values: dict[str, str]
    rearranged_expression: str | None
    substitution_expression: str | None
    intermediate_results: tuple[str, ...]
    final_numerical_result: str | None
    final_unit: str | None
    significant_figure_information: SignificantFigureInfo | None
    assumptions: str | None
    source_citations: tuple[str, ...]
    warnings: tuple[str, ...]
    status: str
    missing_variables: tuple[str, ...] = ()
    possible_solutions: tuple[str, ...] = ()


def calculate(
    equation: EquationDefinition,
    known_values: dict[str, Any],
    target_variable: str,
    *,
    allow_unverified: bool = False,
) -> CalculationResult:
    if not isinstance(allow_unverified, bool):
        raise TypeError("allow_unverified must be a boolean")
    if equation.verification_status not in {
        "verified",
        "partially_verified",
        "unverified",
    }:
        raise ValueError(
            f"unsupported equation verification status "
            f"{equation.verification_status!r}"
        )
    if equation.verification_status == "unverified" and not allow_unverified:
        raise ValueError(
            f"equation {equation.name!r} is unverified; explicitly set "
            "allow_unverified=True only for experimental use"
        )
    if equation.verification_status == "unverified":
        verification_warnings = (
            "This equation is unverified and is being used only because "
            "experimental use was explicitly enabled.",
        )
    elif equation.verification_status == "partially_verified":
        verification_warnings = ("This equation is only partially verified.",)
    else:
        verification_warnings = ()
    variables = equation.variable_map
    if target_variable not in variables:
        raise ValueError(f"unknown target variable {target_variable!r}")
    target = variables[target_variable]
    if not target.can_be_unknown:
        raise ValueError(f"variable {target_variable!r} cannot be an unknown")

    supplied = dict(known_values)
    originals: dict[str, str] = {}
    original_units: dict[str, str] = {}
    converted: dict[str, str] = {}
    quantities: dict[str, Any] = {}
    missing: list[str] = []
    unit_warnings: list[str] = []
    for symbol, variable in variables.items():
        if symbol == target_variable:
            continue
        raw = supplied.get(symbol)
        if raw is None and variable.constant_value is not None:
            raw = {
                "value": variable.constant_value,
                "unit": variable.constant_unit or variable.unit,
            }
        if raw is None:
            missing.append(symbol)
            continue
        if variable.unit is None:
            raise ValueError(f"variable {symbol!r} has no declared unit")
        value, source_unit = _quantity_input(raw, variable.unit)
        quantity = parse_quantity(value, source_unit)
        normalized = convert_quantity(quantity, variable.unit)
        originals[symbol] = value
        original_units[symbol] = source_unit
        converted[symbol] = str(normalized.magnitude)
        quantities[symbol] = normalized
        if quantity.units == unit_registry.parse_units("solar_mass"):
            unit_warnings.append(_SOLAR_MASS_WARNING)

    if missing:
        return _result(
            equation,
            target_variable,
            status="missing_information",
            missing_variables=tuple(missing),
            known_values=originals,
            original_units=original_units,
            converted_values=converted,
            warnings=(*unit_warnings, *verification_warnings),
        )

    validate_equation_dimensions(equation)
    if target.unit is None:
        raise ValueError(f"target variable {target_variable!r} has no declared unit")

    solved = solve_for_variable(equation, target_variable)
    if solved.status == "no_solution":
        return _result(
            equation,
            target_variable,
            status="no_solution",
            known_values=originals,
            original_units=original_units,
            converted_values=converted,
            warnings=(*unit_warnings, *verification_warnings),
        )
    if solved.status == "multiple_solutions":
        return _result(
            equation,
            target_variable,
            status="ambiguous_solution",
            known_values=originals,
            original_units=original_units,
            converted_values=converted,
            possible_solutions=tuple(sp.sstr(item) for item in solved.solutions),
            warnings=(*unit_warnings, *verification_warnings),
        )

    solution = solved.solutions[0]
    solved_unit = unit_of_expression(equation, solution)
    target_quantity = parse_quantity("1", target.unit)
    try:
        solved_unit.to(target_quantity.units)
    except pint.errors.DimensionalityError as error:
        raise ValueError(
            "solved expression dimensions do not match the target variable unit"
        ) from error
    substitutions = {
        sp.Symbol(symbol): sp.Rational(str(quantity.magnitude))
        for symbol, quantity in quantities.items()
    }
    substitution_expression = sp.sstr(solution.subs(substitutions))
    numeric_result = sp.N(solution.subs(substitutions), 50)
    if numeric_result.is_real is False or numeric_result.is_finite is False:
        return _result(
            equation,
            target_variable,
            status="invalid_result",
            known_values=originals,
            original_units=original_units,
            converted_values=converted,
            rearranged_expression=sp.sstr(solution),
            substitution_expression=substitution_expression,
            warnings=(
                *unit_warnings,
                *verification_warnings,
                "The computed solution is not a finite real quantity.",
            ),
        )

    precision_values = {
        symbol: value
        for symbol, value in originals.items()
        if variables[symbol].role != "constant"
    }
    precision = precision_for_inputs(precision_values)
    result_decimal = Decimal(str(numeric_result))
    if precision.reported_significant_figures is not None:
        result_decimal = round_to_significant_figures(
            result_decimal,
            precision.reported_significant_figures,
        )
    return _result(
        equation,
        target_variable,
        status="success",
        known_values=originals,
        original_units=original_units,
        converted_values=converted,
        rearranged_expression=f"{target_variable} = {sp.sstr(solution)}",
        substitution_expression=substitution_expression,
        intermediate_results=(f"Unrounded symbolic numeric value: {numeric_result}",),
        final_numerical_result=str(result_decimal),
        final_unit=target.unit,
        significant_figure_information=precision,
        warnings=(*unit_warnings, *verification_warnings),
    )


def _quantity_input(raw: Any, default_unit: str) -> tuple[str, str]:
    if isinstance(raw, dict):
        value = raw.get("value")
        unit = raw.get("unit", default_unit)
    elif isinstance(raw, tuple) and len(raw) == 2:
        value, unit = raw
    else:
        value, unit = raw, default_unit
    if not isinstance(value, str):
        raise TypeError("known values must contain decimal strings")
    if not isinstance(unit, str):
        raise TypeError("known value units must be strings")
    try:
        decimal_value = Decimal(value)
    except InvalidOperation as error:
        raise ValueError("known values must be valid decimal strings") from error
    if not decimal_value.is_finite():
        raise ValueError("known values must be finite")
    return value, unit


def _result(
    equation: EquationDefinition,
    target_symbol: str,
    *,
    status: str,
    missing_variables: tuple[str, ...] = (),
    known_values: dict[str, str] | None = None,
    original_units: dict[str, str] | None = None,
    converted_values: dict[str, str] | None = None,
    rearranged_expression: str | None = None,
    substitution_expression: str | None = None,
    intermediate_results: tuple[str, ...] = (),
    final_numerical_result: str | None = None,
    final_unit: str | None = None,
    significant_figure_information: SignificantFigureInfo | None = None,
    warnings: tuple[str, ...] = (),
    possible_solutions: tuple[str, ...] = (),
) -> CalculationResult:
    variable = equation.variable_map[target_symbol]
    return CalculationResult(
        equation_id=equation.equation_id,
        equation_name=equation.name,
        verification_status=equation.verification_status,
        target_symbol=target_symbol,
        target_variable_name=variable.name,
        known_values=known_values or {},
        original_units=original_units or {},
        converted_values=converted_values or {},
        rearranged_expression=rearranged_expression,
        substitution_expression=substitution_expression,
        intermediate_results=intermediate_results,
        final_numerical_result=final_numerical_result,
        final_unit=final_unit,
        significant_figure_information=significant_figure_information,
        assumptions=equation.assumptions,
        warnings=warnings,
        status=status,
        missing_variables=missing_variables,
        possible_solutions=possible_solutions,
        source_citations=tuple(
            dict.fromkeys(
                (
                    *equation.source_citations,
                    *(
                        _SOLAR_MASS_CITATIONS
                        if any(
                            unit.casefold()
                            in {"solar_mass", "solar_masses", "m_sun"}
                            for unit in (original_units or {}).values()
                        )
                        else ()
                    ),
                )
            )
        ),
    )
