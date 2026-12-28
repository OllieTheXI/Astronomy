"""Position-preserving deterministic tokenization."""

import re

from astrosolver.parser.models import Token

_TOKEN_PATTERN = re.compile(
    r"""
    (?P<number>[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)
    |(?P<identifier>[A-Za-z][A-Za-z0-9+.-]*\d[A-Za-z0-9+.-]*)
    |(?P<word>[^\W\d_]+(?:[-'][^\W\d_]+)*)
    |(?P<symbol>[^\w\s])
    """,
    re.VERBOSE,
)
_WHITESPACE = re.compile(r"\s+")


def tokenize(text: str) -> tuple[Token, ...]:
    if not isinstance(text, str):
        raise TypeError("question text must be a string")
    return tuple(
        Token(
            text=match.group(),
            kind=match.lastgroup or "symbol",
            start=match.start(),
            end=match.end(),
        )
        for match in _TOKEN_PATTERN.finditer(text)
    )


def normalize_text(text: str) -> str:
    if not isinstance(text, str):
        raise TypeError("question text must be a string")
    return _WHITESPACE.sub(" ", text.casefold()).strip()
