"""Restricted parsing of database equation expressions into SymPy."""

import ast
from dataclasses import dataclass
import operator
import sqlite3
from collections.abc import Sequence

import sympy as sp

from astrosolver.db.repository import Equation, Variable
from astrosolver.validation.equation_validator import validate_expression

_BINARY_OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
    ast.Mod: sp.Mod,
}
_UNARY_OPERATORS = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_FUNCTIONS = {
    "abs": sp.Abs,
    "exp": sp.exp,
    "log": sp.log,
    "log10": lambda value: sp.log(value, 10),
    "sin": sp.sin,
    "cos": sp.cos,
    "tan": sp.tan,
    "sqrt": sp.sqrt,
}
_MAX_EXPRESSION_LENGTH = 2048
_MAX_EXPRESSION_NODES = 256
_MAX_LITERAL_EXPONENT = 10000


@dataclass(frozen=True)
class VariableDefinition:
    symbol: str
    name: str
    unit: str | None
    role: str
    can_be_unknown: bool
    constant_value: str | None = None
    constant_unit: str | None = None
    constant_id: int | None = None


@dataclass(frozen=True)
class EquationDefinition:
    equation_id: int
    name: str
    formula: str
    expression: sp.Expr
    variables: tuple[VariableDefinition, ...]
    assumptions: str | None
    validity_conditions: str | None
    verification_status: str
    source_citations: tuple[str, ...] = ()

    @property
    def variable_map(self) -> dict[str, VariableDefinition]:
        return {variable.symbol: variable for variable in self.variables}


def parse_equation(
    equation: Equation,
    variables: Sequence[Variable],
) -> EquationDefinition:
    if equation.expression is None:
        raise ValueError(f"equation {equation.equation_id} has no expression")
    if len(equation.expression) > _MAX_EXPRESSION_LENGTH:
        raise ValueError("equation expression exceeds the supported length")
    try:
        tree = ast.parse(equation.expression, mode="eval")
    except SyntaxError as error:
        raise ValueError("equation expression is malformed") from error
    nodes = tuple(ast.walk(tree))
    if len(nodes) > _MAX_EXPRESSION_NODES:
        raise ValueError("equation expression is too complex")
    symbols = {variable.symbol for variable in variables}
    validate_expression(equation.expression, symbols)
    parsed_variables = tuple(
        VariableDefinition(
            symbol=variable.symbol,
            name=variable.name,
            unit=variable.unit,
            role=variable.role,
            can_be_unknown=bool(variable.can_be_unknown),
            constant_id=variable.constant_id,
        )
        for variable in variables
    )
    expression = _ExpressionBuilder(symbols).build(tree.body)
    return EquationDefinition(
        equation_id=equation.equation_id,
        name=equation.name,
        formula=equation.formula,
        expression=expression,
        variables=parsed_variables,
        assumptions=equation.assumptions,
        validity_conditions=equation.validity_conditions,
        verification_status=equation.verification_status,
    )


def load_equation_definition(
    connection: sqlite3.Connection,
    equation_id: int,
) -> EquationDefinition:
    equation = connection.execute(
        "SELECT * FROM equations WHERE equation_id = ?",
        (equation_id,),
    ).fetchone()
    if equation is None:
        raise LookupError(f"equation {equation_id} was not found")
    equation_names = tuple(
        column[0] for column in connection.execute(
            "SELECT * FROM equations WHERE equation_id = ?",
            (equation_id,),
        ).description or ()
    )
    equation_model = Equation(**dict(zip(equation_names, equation)))

    rows = connection.execute(
        """
        SELECT variables.*,
               constants.value AS constant_value,
               constants.unit AS constant_unit
        FROM variables
        LEFT JOIN constants ON constants.constant_id = variables.constant_id
        WHERE variables.equation_id = ?
        ORDER BY variables.variable_id
        """,
        (equation_id,),
    )
    variable_models = []
    enriched: dict[str, tuple[str | None, str | None]] = {}
    for row in rows.fetchall():
        names = tuple(column[0] for column in rows.description or ())
        values = dict(zip(names, row))
        enriched[values["symbol"]] = (
            values["constant_value"],
            values["constant_unit"],
        )
        variable_fields = {
            field: values[field]
            for field in Variable.__dataclass_fields__
        }
        variable_models.append(Variable(**variable_fields))

    definition = parse_equation(equation_model, variable_models)
    definition = EquationDefinition(
        **{
            **definition.__dict__,
            "variables": tuple(
                VariableDefinition(
                    **{
                        **variable.__dict__,
                        "constant_value": enriched[variable.symbol][0],
                        "constant_unit": enriched[variable.symbol][1],
                    }
                )
                for variable in definition.variables
            ),
        }
    )
    citation_rows = connection.execute(
        """
        SELECT sources.citation
        FROM sources
        WHERE sources.source_id = ?
        UNION
        SELECT sources.citation
        FROM equation_sources
        JOIN sources ON sources.source_id = equation_sources.source_id
        WHERE equation_sources.equation_id = ?
        ORDER BY citation
        """,
        (equation_model.primary_source_id, equation_id),
    ).fetchall()
    return EquationDefinition(
        **{
            **definition.__dict__,
            "source_citations": tuple(row[0] for row in citation_rows),
        }
    )


class _ExpressionBuilder:
    def __init__(self, symbols: set[str]) -> None:
        self.symbols = symbols

    def build(self, node: ast.AST) -> sp.Expr:
        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool) or not isinstance(
                node.value, (int, float)
            ):
                raise ValueError("only real numeric literals are supported")
            return sp.Rational(str(node.value))
        if isinstance(node, ast.Name):
            if node.id == "pi":
                return sp.pi
            if node.id == "e":
                return sp.E
            if node.id not in self.symbols:
                raise ValueError(f"unknown symbol {node.id!r}")
            return sp.Symbol(node.id)
        if isinstance(node, ast.BinOp):
            operation = _BINARY_OPERATORS.get(type(node.op))
            if operation is None:
                raise ValueError("unsupported binary operator")
            if isinstance(node.op, ast.Pow) and isinstance(
                node.right, ast.Constant
            ):
                exponent = node.right.value
                if isinstance(exponent, (int, float)) and abs(exponent) > (
                    _MAX_LITERAL_EXPONENT
                ):
                    raise ValueError("equation exponent exceeds supported bounds")
            return operation(self.build(node.left), self.build(node.right))
        if isinstance(node, ast.UnaryOp):
            operation = _UNARY_OPERATORS.get(type(node.op))
            if operation is None:
                raise ValueError("unsupported unary operator")
            return operation(self.build(node.operand))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            function = _FUNCTIONS.get(node.func.id)
            if function is None or node.keywords:
                raise ValueError("unsupported mathematical function")
            arguments = [self.build(argument) for argument in node.args]
            if len(arguments) != 1:
                raise ValueError(
                    f"function {node.func.id!r} requires exactly one argument"
                )
            return function(arguments[0])
        raise ValueError(
            f"unsupported expression syntax: {type(node).__name__}"
        )
