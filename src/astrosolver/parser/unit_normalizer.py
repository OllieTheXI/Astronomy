"""Normalize a deliberately small, explicit set of common astronomy units."""

import re

from astrosolver.parser.models import NormalizedUnit

_UNIT_ALIASES = {
    "solar radii": "solar_radius",
    "solar radius": "solar_radius",
    "r_sun": "solar_radius",
    "solar masses": "solar_mass",
    "solar mass": "solar_mass",
    "m_sun": "solar_mass",
    "m☉": "solar_mass",
    "solar luminosities": "solar_luminosity",
    "solar luminosity": "solar_luminosity",
    "l_sun": "solar_luminosity",
    "kiloparsecs": "kiloparsec",
    "kiloparsec": "kiloparsec",
    "megaparsecs": "megaparsec",
    "megaparsec": "megaparsec",
    "parsecs": "parsec",
    "parsec": "parsec",
    "pc": "parsec",
    "light-years": "light_year",
    "light year": "light_year",
    "light years": "light_year",
    "astronomical units": "astronomical_unit",
    "astronomical unit": "astronomical_unit",
    "au": "astronomical_unit",
    "arcseconds": "arcsecond",
    "arcsecond": "arcsecond",
    "arcsecs": "arcsecond",
    "arcsec": "arcsecond",
    "milliarcseconds": "milliarcsecond",
    "milliarcsecond": "milliarcsecond",
    "mas": "milliarcsecond",
    "kilometers per second": "kilometer / second",
    "kilometer per second": "kilometer / second",
    "km/s": "kilometer / second",
    "meters per second": "meter / second",
    "meter per second": "meter / second",
    "m/s": "meter / second",
    "kilometers": "kilometer",
    "kilometer": "kilometer",
    "km": "kilometer",
    "meters": "meter",
    "meter": "meter",
    "metres": "meter",
    "metre": "meter",
    "seconds": "second",
    "second": "second",
    "secs": "second",
    "sec": "second",
    "years": "year",
    "year": "year",
    "yr": "year",
    "kelvins": "kelvin",
    "kelvin": "kelvin",
    "degrees celsius": "degree_Celsius",
    "degree celsius": "degree_Celsius",
    "watts": "watt",
    "watt": "watt",
    "kilograms": "kilogram",
    "kilogram": "kilogram",
    "kg": "kilogram",
    "dimensionless": "dimensionless",
}
_ALIASES_BY_LENGTH = tuple(
    sorted(_UNIT_ALIASES, key=len, reverse=True)
)
_WORD_BOUNDARY = re.compile(r"^[A-Za-z_]+$")
_AMBIGUOUS_UNITS = {
    "m": ("meter", "magnitude"),
    "k": ("kelvin", "kilo-prefix"),
    "mag": ("apparent magnitude", "magnitude"),
}


def normalize_unit(text: str) -> NormalizedUnit:
    if not isinstance(text, str):
        raise TypeError("unit text must be a string")
    original = text.strip()
    if original == "K":
        return NormalizedUnit(original=original, unit="kelvin")
    key = original.casefold()
    if key in _AMBIGUOUS_UNITS:
        return NormalizedUnit(
            original=original,
            unit=None,
            ambiguous=True,
            candidates=_AMBIGUOUS_UNITS[key],
        )
    unit = _UNIT_ALIASES.get(key)
    if unit is not None:
        return NormalizedUnit(original=original, unit=unit)
    return NormalizedUnit(original=original, unit=None)


def match_unit_suffix(text: str, start: int) -> tuple[int, NormalizedUnit] | None:
    """Return the longest recognized unit immediately following a number."""
    cursor = start
    while cursor < len(text) and text[cursor].isspace():
        cursor += 1
    if cursor == len(text):
        return None

    suffix = text[cursor:]
    if suffix.startswith("K") and (
        len(suffix) == 1
        or not (suffix[1].isalnum() or suffix[1] == "_")
    ):
        end = cursor + 1
        return end, normalize_unit(text[cursor:end])
    ambiguous_matches = []
    for alias in _AMBIGUOUS_UNITS:
        match = _match_alias(suffix, alias)
        if match is not None:
            ambiguous_matches.append((match, alias))
    if ambiguous_matches:
        length, alias = max(ambiguous_matches)
        end = cursor + length
        return end, normalize_unit(text[cursor:end])

    for alias in _ALIASES_BY_LENGTH:
        length = _match_alias(suffix, alias)
        if length is not None:
            end = cursor + length
            return end, normalize_unit(text[cursor:end])
    return None


def _match_alias(text: str, alias: str) -> int | None:
    if text[: len(alias)].casefold() != alias.casefold():
        return None
    if _WORD_BOUNDARY.fullmatch(alias[-1]):
        if len(text) > len(alias) and (
            text[len(alias)].isalnum() or text[len(alias)] == "_"
        ):
            return None
    return len(alias)
