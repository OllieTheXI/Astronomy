"""Human-readable equation and variable formatting for local interfaces."""

import re
from collections.abc import Mapping, Sequence
from typing import Any

_GREEK_SYMBOLS = {
    "lambda": "λ",
    "pi": "π",
    "rho": "ρ",
    "sigma": "σ",
}
_SUBSCRIPT_DIGITS = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")
_SUPERSCRIPT_DIGITS = str.maketrans("0123456789+-", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻")


def display_symbol(symbol: str) -> str:
    if symbol == "lambda_peak":
        return "λ_peak"
    if symbol in _GREEK_SYMBOLS:
        return _GREEK_SYMBOLS[symbol]
    return re.sub(
        r"([A-Za-z])([0-9]+)$",
        lambda match: match.group(1) + match.group(2).translate(
            _SUBSCRIPT_DIGITS
        ),
        symbol,
    )


def format_formula(
    formula: str,
    variables: Sequence[Mapping[str, Any]] = (),
) -> str:
    formatted = formula
    symbols = {
        str(variable["symbol"])
        for variable in variables
        if variable.get("symbol")
    }
    symbols.update(_GREEK_SYMBOLS)
    symbols.add("lambda_peak")
    for symbol in sorted(symbols, key=len, reverse=True):
        formatted = re.sub(
            rf"(?<![A-Za-z0-9_]){re.escape(symbol)}(?![A-Za-z0-9_])",
            display_symbol(symbol),
            formatted,
        )
    formatted = re.sub(r"\bsqrt\b", "√", formatted)
    formatted = re.sub(r"\blog10\b", "log₁₀", formatted)
    formatted = re.sub(
        r"\^([0-9+-]+)",
        lambda match: match.group(1).translate(_SUPERSCRIPT_DIGITS),
        formatted,
    )
    return formatted.replace("*", "·")


def clean_status_text(text: str) -> str:
    cleaned = re.sub(
        r"\s*;?\s*verification(?:\s+status)?:\s*[a-z_]+",
        "",
        text,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"\(\s*\)", "", cleaned)
    return re.sub(r"[ \t]{2,}", " ", cleaned)


def humanize_status(status: str) -> str:
    return " ".join(status.split("_")).capitalize()


def format_variable_definitions(
    variables: Sequence[Mapping[str, Any]],
) -> str:
    definitions = [
        f"{display_symbol(str(variable['symbol']))} is "
        f"{str(variable['name']).strip()}"
        for variable in variables
        if variable.get("symbol") and variable.get("name")
    ]
    if not definitions:
        return ""
    if len(definitions) == 1:
        return f"Where {definitions[0]}."
    return f"Where {', '.join(definitions[:-1])}, and {definitions[-1]}."


def format_equation(
    name: str,
    formula: str,
    variables: Sequence[Mapping[str, Any]] = (),
) -> str:
    lines = [f"{name}: {format_formula(formula, variables)}"]
    definitions = format_variable_definitions(variables)
    if definitions:
        lines.append(definitions)
    return "\n".join(lines)


def format_equation_details(
    *,
    assumptions: str | None,
    validity_conditions: str | None,
    description: str | None = None,
) -> str:
    details = []
    if description:
        details.append(f"Scientific context: {description}")
    if assumptions:
        details.append(f"Assumptions: {assumptions}")
    if validity_conditions:
        details.append(f"Validity regime: {validity_conditions}")
    return "\n".join(details)
