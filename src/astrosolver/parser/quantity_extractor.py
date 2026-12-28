"""Extract decimal quantities and explicit unit aliases from question text."""

from decimal import Decimal, InvalidOperation
import re

from astrosolver.parser.models import ParsedQuantity
from astrosolver.parser.unit_normalizer import match_unit_suffix

_NUMBER = re.compile(
    r"""
    (?<![\w.])
    (?P<number>
        [+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?
        (?:\s*[×x]\s*10\s*\^?\s*[+-]?\d+)?
    )
    (?![\w.])
    """,
    re.IGNORECASE | re.VERBOSE,
)
_POWER_TEN = re.compile(
    r"^(?P<coefficient>[+-]?(?:\d+(?:\.\d*)?|\.\d*))"
    r"\s*[×x]\s*10\s*\^?\s*(?P<exponent>[+-]?\d+)$",
    re.IGNORECASE,
)


def extract_quantities(text: str) -> tuple[ParsedQuantity, ...]:
    if not isinstance(text, str):
        raise TypeError("question text must be a string")
    quantities = []
    for match in _NUMBER.finditer(text):
        raw_value = match.group("number").strip()
        value = _canonical_value(raw_value)
        try:
            if not Decimal(value).is_finite():
                continue
        except InvalidOperation:
            continue

        end = match.end()
        raw_unit = None
        normalized_unit = None
        ambiguity = None
        unit_candidates: tuple[str, ...] = ()
        unit_match = match_unit_suffix(text, end)
        if unit_match is not None:
            end, unit = unit_match
            raw_unit = unit.original
            normalized_unit = unit.unit
            if unit.ambiguous:
                ambiguity = f"Unit {unit.original!r} has multiple meanings."
                unit_candidates = unit.candidates
        quantities.append(
            ParsedQuantity(
                raw_value=raw_value,
                value=value,
                raw_unit=raw_unit,
                normalized_unit=normalized_unit,
                start=match.start(),
                end=end,
                ambiguity=ambiguity,
                unit_candidates=unit_candidates,
            )
        )
    return tuple(quantities)


def _canonical_value(raw_value: str) -> str:
    power = _POWER_TEN.fullmatch(raw_value)
    if power is None:
        return raw_value
    return f"{power.group('coefficient')}e{power.group('exponent')}"
