"""Symbolic equation rearrangement with explicit ambiguity reporting."""

from dataclasses import dataclass

import sympy as sp

from astrosolver.math_engine.expression_parser import EquationDefinition


@dataclass(frozen=True)
class SolveResult:
    target_symbol: str
    solutions: tuple[sp.Expr, ...]
    status: str


def solve_for_variable(
    equation: EquationDefinition,
    target_symbol: str,
) -> SolveResult:
    if target_symbol not in equation.variable_map:
        raise ValueError(f"unknown target variable {target_symbol!r}")
    variable = equation.variable_map[target_symbol]
    if not variable.can_be_unknown:
        raise ValueError(f"variable {target_symbol!r} cannot be an unknown")
    symbol = sp.Symbol(target_symbol)
    solutions = tuple(
        sp.solve(sp.Eq(equation.expression, 0), symbol, dict=False)
    )
    status = (
        "no_solution"
        if not solutions
        else "unique"
        if len(solutions) == 1
        else "multiple_solutions"
    )
    return SolveResult(target_symbol, solutions, status)
