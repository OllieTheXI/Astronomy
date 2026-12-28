"""Safe syntax validation for machine-readable equation expressions."""

import ast

_FUNCTIONS = frozenset(
    {"abs", "exp", "log", "log10", "sin", "cos", "tan", "sqrt"}
)
_CONSTANTS = frozenset({"e", "pi"})
_OPERATORS = (
    ast.Add,
    ast.Sub,
    ast.Mult,
    ast.Div,
    ast.Pow,
    ast.Mod,
    ast.UAdd,
    ast.USub,
)


def validate_expression(expression: object, symbols: set[str]) -> str:
    if not isinstance(expression, str) or not expression.strip():
        raise ValueError("expression must be a non-empty string")
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as error:
        raise ValueError("expression is malformed") from error

    for node in ast.walk(tree):
        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool) or not isinstance(
                node.value, (int, float)
            ):
                raise ValueError("expression contains a non-numeric literal")
        elif isinstance(node, ast.Name):
            if node.id in _FUNCTIONS:
                parent = _parent_of_call_name(tree, node)
                if not parent:
                    raise ValueError(f"unknown symbol {node.id!r}")
            elif node.id not in symbols and node.id not in _CONSTANTS:
                raise ValueError(f"unknown symbol {node.id!r}")
        elif isinstance(node, ast.Call):
            if (
                not isinstance(node.func, ast.Name)
                or node.func.id not in _FUNCTIONS
                or node.keywords
            ):
                raise ValueError("expression contains an unsupported function call")
        elif isinstance(
            node,
            _OPERATORS
            + (ast.BinOp, ast.UnaryOp, ast.Expression, ast.Load, ast.Call),
        ):
            continue
        elif isinstance(node, (ast.operator, ast.unaryop)):
            continue
        else:
            raise ValueError(
                f"expression contains unsupported syntax: {type(node).__name__}"
            )
    return expression


def _parent_of_call_name(tree: ast.AST, name: ast.Name) -> bool:
    return any(
        isinstance(node, ast.Call) and node.func is name
        for node in ast.walk(tree)
    )
