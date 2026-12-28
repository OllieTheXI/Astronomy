"""Match deterministic question features against initialized SQLite records."""

import re
import sqlite3
from collections import defaultdict

from astrosolver.parser.models import (
    ConceptMatch,
    EquationMatch,
    FactLookupIntent,
    ObjectMatch,
    ParsedQuantity,
    ParsedQuestion,
)
from astrosolver.parser.quantity_extractor import extract_quantities
from astrosolver.parser.tokenizer import normalize_text, tokenize
from astrosolver.parser.unit_normalizer import normalize_unit

_CALCULATION_CUES = (
    "calculate",
    "compute",
    "determine",
    "estimate",
    "find",
    "solve",
)
_EXPLANATION_CUES = ("define", "describe", "explain", "what is", "what are")
_COMPARISON_CUES = ("compare", "difference between", "versus", "vs.")
_PROPERTY_SYNONYMS = {
    "absolute_magnitude": ("absolute magnitude", "intrinsic magnitude"),
    "apparent_magnitude": (
        "apparent magnitude",
        "apparent brightness",
        "visual magnitude",
        "how bright",
    ),
    "distance": ("distance", "how far", "separation", "how distant"),
    "mass": ("mass", "how heavy", "weigh", "weight"),
    "luminosity": (
        "luminosity",
        "intrinsic brightness",
        "energy output",
        "how luminous",
    ),
    "temperature": ("surface temperature", "temperature", "how hot"),
    "angular_size": ("angular size", "apparent size"),
    "physical_size": ("physical size", "diameter", "how large"),
    "radius": ("radius",),
    "redshift": ("redshift",),
    "morphological_class": (
        "morphological class",
        "morphology",
        "galaxy type",
    ),
}
_COMPARISON_PATTERN = re.compile(
    r"\b(?:compare|comparison|contrast|versus|vs\.?|difference|differ)\b",
    re.IGNORECASE,
)
_TARGET_TERMS = {
    "distance": ("distance",),
    "luminosity": ("luminosity",),
    "radius": ("radius",),
    "temperature": ("temperature",),
    "period": ("period",),
    "wavelength": ("wavelength", "peak wavelength"),
    "mass": ("mass",),
    "velocity": ("velocity", "speed"),
    "age": ("age",),
}
_STOP_WORDS = frozenset(
    {
        "a", "an", "and", "are", "calculate", "compute", "could", "for",
        "from", "give", "how", "i", "in", "is", "it", "me", "of", "on",
        "please", "the", "to", "what", "with",
    }
)


def parse_question(
    connection: sqlite3.Connection,
    text: str,
) -> ParsedQuestion:
    if not isinstance(text, str):
        raise TypeError("question text must be a string")
    normalized = normalize_text(text)
    quantities = extract_quantities(text)
    objects = _match_objects(connection, text)
    concepts = _match_concepts(connection, text)
    equations = _match_equations(connection, text)
    intent = _classify_intent(normalized)
    fact_intent = _make_fact_lookup_intent(text, objects, intent)
    if intent == "calculate":
        target_symbol, target_candidates = _infer_target(
            connection, text, equations, quantities
        )
    else:
        target_symbol, target_candidates = None, ()
    ambiguities = [
        quantity.ambiguity
        for quantity in quantities
        if quantity.ambiguity is not None
    ]
    if len(objects) > 1:
        ambiguities.append(
            "The question names multiple astronomical objects."
        )
    if len(equations) > 1 and equations[0].score == equations[1].score:
        ambiguities.append(
            "Multiple equations match equally well; no equation was selected."
        )
    if len(target_candidates) > 1:
        ambiguities.append(
            "Multiple output variables match the requested quantity."
        )
    return ParsedQuestion(
        original_text=text,
        normalized_text=normalized,
        tokens=tokenize(text),
        quantities=quantities,
        intent=intent,
        object_matches=objects,
        concept_matches=concepts,
        equation_matches=equations,
        target_symbol=target_symbol,
        target_candidates=target_candidates,
        ambiguities=tuple(dict.fromkeys(ambiguities)),
        fact_lookup_intent=fact_intent,
    )


def _make_fact_lookup_intent(
    text: str,
    objects: tuple[ObjectMatch, ...],
    parsed_intent: str,
) -> FactLookupIntent:
    property_name = "generic"
    for candidate, synonyms in _PROPERTY_SYNONYMS.items():
        if any(_contains_phrase(text, synonym) for synonym in synonyms):
            property_name = candidate
            break
    is_comparison = len(objects) > 1 or (
        parsed_intent == "compare" or _COMPARISON_PATTERN.search(text) is not None
    )
    return FactLookupIntent(
        object_names=[match.primary_name for match in objects],
        property_name=property_name,
        is_comparison=is_comparison,
    )


def _match_objects(
    connection: sqlite3.Connection,
    text: str,
) -> tuple[ObjectMatch, ...]:
    rows = connection.execute(
        """
        SELECT object_id, primary_name, object_type
        FROM astronomical_objects
        ORDER BY object_id
        """
    ).fetchall()
    aliases = connection.execute(
        """
        SELECT objects.object_id, objects.primary_name, objects.object_type,
               object_aliases.alias
        FROM object_aliases
        JOIN astronomical_objects AS objects
            ON objects.object_id = object_aliases.object_id
        ORDER BY objects.object_id, object_aliases.alias
        """
    ).fetchall()
    candidates = [
        (row[0], row[1], row[2], row[1])
        for row in rows
    ] + [
        (row[0], row[1], row[2], row[3])
        for row in aliases
    ]
    located: list[tuple[int, int, ObjectMatch]] = []
    for object_id, primary_name, object_type, phrase in candidates:
        for start, end in _phrase_spans(text, phrase):
            located.append(
                (
                    start,
                    end,
                    ObjectMatch(
                        object_id=object_id,
                        primary_name=primary_name,
                        object_type=object_type,
                        matched_text=phrase,
                    ),
                )
            )
    selected_spans: list[tuple[int, int, ObjectMatch]] = []
    for candidate in sorted(
        located,
        key=lambda item: (item[0], -(item[1] - item[0]), item[2].object_id),
    ):
        start, end, _ = candidate
        if any(
            selected_start <= start
            and end <= selected_end
            and (
                (selected_start, selected_end) != (start, end)
                or selected_match.object_id == candidate[2].object_id
            )
            for selected_start, selected_end, selected_match in selected_spans
        ):
            continue
        selected_spans.append(candidate)

    matches: dict[int, ObjectMatch] = {}
    for _, _, match in selected_spans:
        current = matches.get(match.object_id)
        if current is None or len(match.matched_text) > len(current.matched_text):
            matches[match.object_id] = match
    return tuple(sorted(matches.values(), key=lambda item: item.object_id))


def _match_concepts(
    connection: sqlite3.Connection,
    text: str,
) -> tuple[ConceptMatch, ...]:
    rows = connection.execute(
        """
        SELECT concepts.concept_id, concepts.name,
               concepts.verification_status, synonyms.term, equations.name
        FROM concepts
        LEFT JOIN synonyms ON synonyms.concept_id = concepts.concept_id
        LEFT JOIN equations ON equations.concept_id = concepts.concept_id
        ORDER BY concepts.concept_id, synonyms.term
        """
    ).fetchall()
    matches: dict[int, ConceptMatch] = {}
    for concept_id, name, status, synonym, equation_name in rows:
        for term in (name, synonym, equation_name):
            if term and _contains_phrase(text, term):
                current = matches.get(concept_id)
                if current is None or len(term) > len(current.matched_term):
                    matches[concept_id] = ConceptMatch(
                        concept_id=concept_id,
                        name=name,
                        matched_term=term,
                        verification_status=status,
                    )
    return tuple(sorted(matches.values(), key=lambda item: item.concept_id))


def _match_equations(
    connection: sqlite3.Connection,
    text: str,
) -> tuple[EquationMatch, ...]:
    equation_rows = connection.execute(
        """
        SELECT equations.equation_id, equations.name, equations.category,
               equations.verification_status, concepts.name, synonyms.term
        FROM equations
        JOIN concepts ON concepts.concept_id = equations.concept_id
        LEFT JOIN synonyms ON synonyms.concept_id = concepts.concept_id
        ORDER BY equations.equation_id
        """
    ).fetchall()
    variable_rows = connection.execute(
        """
        SELECT variables.equation_id, variables.name, variables.symbol
        FROM variables
        ORDER BY variables.equation_id, variables.variable_id
        """
    ).fetchall()
    terms_by_equation: dict[int, list[str]] = defaultdict(list)
    for equation_id, name, symbol in variable_rows:
        terms_by_equation[equation_id].append(name)
        if len(symbol) > 1:
            terms_by_equation[equation_id].append(symbol)

    query_words = {
        word for word in _words(text) if word not in _STOP_WORDS
    }
    matches = []
    labels_by_equation: dict[int, set[str]] = defaultdict(set)
    details_by_equation: dict[int, tuple[str, str | None]] = {}
    for equation_id, name, category, status, concept_name, synonym in equation_rows:
        details_by_equation[equation_id] = (name, status)
        labels_by_equation[equation_id].update(
            label
            for label in (name, category, concept_name, synonym)
            if label
        )
    for equation_id in labels_by_equation:
        name, status = details_by_equation[equation_id]
        labels = labels_by_equation[equation_id] | set(
            terms_by_equation[equation_id]
        )
        label_words: set[str] = set()
        phrase_matches = set()
        for label in labels:
            words = {
                word for word in _words(label) if word not in _STOP_WORDS
            }
            label_words.update(words)
            if _contains_phrase(text, label):
                phrase_matches.add(label.casefold())
        matched = query_words & label_words
        score = len(matched) + sum(
            max(1, len(_words(label)))
            for label in phrase_matches
        )
        if score:
            matches.append(
                EquationMatch(
                    equation_id=equation_id,
                    name=name,
                    score=score,
                    matched_terms=tuple(sorted((*matched, *phrase_matches))),
                    verification_status=status,
                )
            )
    return tuple(
        sorted(matches, key=lambda item: (-item.score, item.equation_id))[:5]
    )


def _infer_target(
    connection: sqlite3.Connection,
    text: str,
    equations: tuple[EquationMatch, ...],
    quantities: tuple[ParsedQuantity, ...],
) -> tuple[str | None, tuple[str, ...]]:
    if not equations:
        return None, ()
    symbols: set[str] = set()
    target_phrase = _requested_target_phrase(text)
    if not target_phrase:
        return None, ()
    target_words = set(_words(target_phrase)) - _STOP_WORDS
    top_score = equations[0].score
    for equation in equations:
        if equation.score < top_score:
            break
        if normalize_text(target_phrase).strip() == normalize_text(
            equation.name
        ):
            continue
        rows = connection.execute(
            """
            SELECT symbol, name, unit
            FROM variables
            WHERE equation_id = ? AND can_be_unknown = 1
            """,
            (equation.equation_id,),
        ).fetchall()
        for symbol, name, unit in rows:
            words = set(_words(name))
            aliases = _TARGET_TERMS.get(name.casefold(), ())
            is_named = bool(words & target_words) or any(
                _contains_phrase(target_phrase, alias) for alias in aliases
            )
            if is_named and not _is_supplied_variable(
                text, name, unit, quantities
            ):
                symbols.add(symbol)
    candidates = tuple(sorted(symbols))
    if len(candidates) == 1:
        return candidates[0], candidates
    return None, candidates


def _requested_target_phrase(text: str) -> str:
    normalized = normalize_text(text)
    if normalized.startswith("how far"):
        return "distance"
    cue = re.search(
        r"\b(?:calculate|compute|determine|estimate|find|solve)\b"
        r"\s+(?:for\s+)?",
        normalized,
    )
    if cue is None:
        return ""
    remainder = normalized[cue.end():]
    stop = re.search(
        r"\b(?:from|using|with|given|when|if|for|of)\b",
        remainder,
    )
    phrase = remainder[:stop.start()] if stop is not None else remainder
    phrase = re.sub(r"^(?:(?:the|a|an)\s+)+", "", phrase)
    return phrase.strip(" \t\n.,?!;:")


def _is_supplied_variable(
    text: str,
    name: str,
    unit: str | None,
    quantities: tuple[ParsedQuantity, ...],
) -> bool:
    if unit is None:
        return False
    expected_unit = normalize_unit(unit).unit or unit.casefold()
    for quantity in quantities:
        actual_unit = quantity.normalized_unit
        if actual_unit is None:
            continue
        actual_unit = normalize_unit(actual_unit).unit or actual_unit.casefold()
        if actual_unit != expected_unit:
            continue
        prefix = text[max(0, quantity.start - 64):quantity.start]
        if any(_contains_phrase(prefix, word) for word in _words(name)):
            return True
    return False


def _classify_intent(text: str) -> str:
    if any(cue in text for cue in _COMPARISON_CUES):
        return "compare"
    if text.startswith(("identify ", "name ", "where is ", "where are ")):
        return "identify_object"
    if any(cue in text for cue in _CALCULATION_CUES) or text.startswith(
        ("how far", "how much", "how many")
    ):
        return "calculate"
    if any(cue in text for cue in _EXPLANATION_CUES):
        return "explain"
    return "unknown"


def _contains_phrase(text: str, phrase: str) -> bool:
    return bool(_phrase_spans(text, phrase))


def _phrase_spans(text: str, phrase: str) -> tuple[tuple[int, int], ...]:
    escaped = re.escape(phrase.casefold()).replace(r"\ ", r"\s+")
    return tuple(
        (match.start(), match.end())
        for match in re.finditer(
            rf"(?<!\w){escaped}(?!\w)",
            text.casefold(),
        )
    )


def _words(text: str) -> tuple[str, ...]:
    return tuple(word.casefold() for word in re.findall(r"[^\W_]+", text))
