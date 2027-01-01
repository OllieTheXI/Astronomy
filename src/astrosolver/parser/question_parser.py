"""Match deterministic question features against initialized SQLite records."""

import re
import sqlite3
from collections import defaultdict

from astrosolver.parser.models import (
    ConceptMatch,
    EquationMatch,
    FactLookupIntent,
    IntentLabel,
    ObjectMatch,
    ParsedQuantity,
    ParsedQuestion,
)
from astrosolver.parser.quantity_extractor import extract_quantities
from astrosolver.parser.tokenizer import normalize_text, tokenize
from astrosolver.parser.unit_normalizer import normalize_unit
from astrosolver.ranking_cache import (
    database_ranking_context,
    load_or_build_ranking_index,
    ranking_cache_path_for_connection,
)
from astrosolver.ranking import (
    DEFAULT_RANKING_CONFIG,
    has_content_support,
    lexical_tokens,
    rank_documents,
)

_CALCULATION_CUES = (
    "calculate",
    "compute",
    "determine",
    "estimate",
    "find",
    "solve",
)
_INTENT_CUES = {
    "define": ("define", "meaning of"),
    "describe": ("describe", "tell me about", "what is", "what are"),
    "explain": ("explain", "why", "how does", "how do", "how can"),
    "identify": ("identify", "name", "which object", "where is", "where are"),
    "list": ("list", "name all", "what types of", "which kinds of"),
    "compare": ("compare", "contrast", "difference", "versus", "vs"),
    "cause": ("what causes", "why does", "why do", "what makes"),
    "effect": ("what happens", "what effect", "how does this affect"),
    "calculation": _CALCULATION_CUES,
    "follow_up": ("what about", "and what about", "then what", "also"),
}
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
_CHUNK_PROMPT = re.compile(
    r"^\s*(?:define|describe|explain|calculate|compute|determine|estimate|"
    r"find|solve|could|would|should|can|will|might|"
    r"does|do|is|are|what\s+(?:is|are|does)|"
    r"tell\s+me\s+about|meaning\s+of|why\s+(?:is|are|does|do)|"
    r"how\s+(?:is|are|does|do)|what\s+causes|what\s+makes)\s+",
    re.IGNORECASE,
)
_CHUNK_BOUNDARY = re.compile(
    r"\b(?:a|an|the|this|that|and|as|because|by|for|from|given|if|in|"
    r"inside|into|of|on|"
    r"outside|that|through|to|using|versus|vs\.?|when|where|with|"
    r"work|works|show|shows|change|changes|measure|measures|relate|"
    r"relates|reveal|reveals|indicate|indicates|demonstrate|"
    r"demonstrates|determine|determines|estimate|estimates|cause|"
    r"causes|form|forms|emit|emits|orbit|orbits|have|has|make|makes|"
    r"provide|provides|explain|explains|describe|describes|"
    r"calculate|calculates|is|are|was|were|does|do|can|will|would|"
    r"exist|exists|become|becomes|appear|appears|found|find|saw|see|"
    r"might|"
    r"should|blue|red|hot|cold|bright|dim|noisy|imaginary|intense|"
    r"larger|smaller|older|younger|hotter|colder|brighter|dimmer|"
    r"re[- ]?emit(?:s)?)\b",
    re.IGNORECASE,
)
_CHUNK_TARGET_VERBS = re.compile(
    r"\b(?:reveal|reveals|indicate|indicates|demonstrate|demonstrates|"
    r"determine|determines|estimate|estimates)\b",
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
    intent_labels = _classify_intents(normalized)
    intent = _classify_intent(normalized, intent_labels)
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
        intent_labels=intent_labels,
        primary_noun_chunks=_extract_primary_noun_chunks(text),
    )


def _extract_primary_noun_chunks(text: str) -> tuple[str, ...]:
    """Extract deterministic entity phrases for whole-chunk validation."""
    candidates: list[str] = []
    if _COMPARISON_PATTERN.search(text):
        segments = re.split(
            r"\b(?:to|with|against|and|versus|vs\.?)\b",
            text,
            flags=re.IGNORECASE,
        )
        candidates.extend(
            _clean_noun_chunk(
                re.sub(
                    r"^\s*(?:compare|comparison|contrast|difference\s+between|"
                    r"between|how\s+heavy)\s+",
                    "",
                    segment,
                    flags=re.IGNORECASE,
                )
            )
            for segment in segments
        )
    else:
        candidates.extend(_determiner_noun_chunks(text))
        candidates.extend(_prepositional_noun_chunks(text))
        prompt = _CHUNK_PROMPT.match(text)
        remainder = text[prompt.end():] if prompt is not None else text
        if re.search(r"\b(?:and|or)\b", remainder, re.IGNORECASE):
            candidates.extend(
                _clean_noun_chunk(segment)
                for segment in re.split(
                    r"\b(?:and|or)\b",
                    remainder,
                    flags=re.IGNORECASE,
                )
            )
        if prompt is not None:
            target_match = _CHUNK_TARGET_VERBS.search(remainder)
            has_target = False
            if target_match is not None:
                target = _clean_noun_chunk(remainder[target_match.end():])
                if target and not target.casefold().startswith("how "):
                    candidates.append(target)
                    has_target = True
            subject = _clean_noun_chunk(remainder)
            if subject and not has_target:
                candidates.append(subject)
        elif not candidates:
            candidates.append(_clean_noun_chunk(text))

    chunks = []
    seen = set()
    for candidate in candidates:
        chunk = _clean_noun_chunk(candidate)
        words = lexical_tokens(chunk)
        if len(words) < 2:
            continue
        key = " ".join(words)
        if key not in seen:
            seen.add(key)
            chunks.append(chunk)
    return tuple(chunks)


def _determiner_noun_chunks(text: str) -> tuple[str, ...]:
    chunks = []
    for match in re.finditer(r"\b(?:a|an|the|this|that)\s+", text, re.IGNORECASE):
        prefix = text[:match.start()].rstrip()
        if not re.search(
            r"\b(?:and|against|around|at|between|by|from|in|inside|of|on|"
            r"through|to|with|versus|vs\.?|is|are|was|were|does|do|can|"
            r"will|would|should|might|find|found|see|saw|has|have|"
            r"contain|contains|called|known)$",
            prefix,
            re.IGNORECASE,
        ):
            continue
        chunk = _clean_noun_chunk(text[match.end():])
        if len(lexical_tokens(chunk)) >= 2:
            chunks.append(chunk)
    return tuple(chunks)


def _prepositional_noun_chunks(text: str) -> tuple[str, ...]:
    chunks = []
    for match in re.finditer(
        r"\b(?P<preposition>around|between|from|in|inside|near|of|on|"
        r"through|to|within|with)\s+",
        text,
        re.IGNORECASE,
    ):
        remainder = text[match.end():]
        first_word = re.match(r"[A-Za-z][A-Za-z'-]*", remainder)
        introduced = re.match(
            r"(?:a|an|the|this|that)\s+",
            remainder,
            re.IGNORECASE,
        )
        property_phrase = re.search(
            r"\b(?:color|colour|distance|mass|luminosity|brightness|"
            r"temperature|size|radius|period|velocity|age|magnitude)\s+$",
            text[:match.start()],
            re.IGNORECASE,
        )
        if (
            introduced is None
            and property_phrase is None
            and (first_word is None or not first_word.group().istitle())
        ):
            continue
        chunk = _clean_noun_chunk(remainder)
        if len(lexical_tokens(chunk)) >= 2:
            chunks.append(chunk)
    return tuple(chunks)


def _clean_noun_chunk(text: str) -> str:
    chunk = text.strip(" \t\n\"'`.,?!;:")
    chunk = re.sub(
        r"^(?:(?:a|an|the|this|that|these|those)\s+)+",
        "",
        chunk,
        flags=re.IGNORECASE,
    )
    boundary = _CHUNK_BOUNDARY.search(chunk)
    if boundary is not None and boundary.start() > 0:
        chunk = chunk[:boundary.start()]
    chunk = re.sub(r"\s+", " ", chunk).strip(" \t\n\"'`.,?!;:")
    words = lexical_tokens(chunk)
    if len(words) > 1:
        chunk = re.sub(r"\s+(?:properties|property)$", "", chunk, flags=re.IGNORECASE)
    return chunk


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
    documents: dict[int, list[str]] = {
        row[0]: [row[1], row[2]] for row in rows
    }
    for object_id, _, _, alias in aliases:
        documents[object_id].append(alias)
    scored = rank_documents(text, documents)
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
                        score=scored.get(object_id, (0.0, ()))[0],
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
    if not matches and scored:
        best_id, (best_score, _) = min(
            scored.items(),
            key=lambda item: (-item[1][0], item[0]),
        )
        if best_score >= DEFAULT_RANKING_CONFIG.minimum_score:
            row = next(candidate for candidate in rows if candidate[0] == best_id)
            matches[best_id] = ObjectMatch(
                object_id=best_id,
                primary_name=row[1],
                object_type=row[2],
                matched_text=row[1],
                score=best_score,
            )
    return tuple(sorted(matches.values(), key=lambda item: item.object_id))


def _match_concepts(
    connection: sqlite3.Connection,
    text: str,
) -> tuple[ConceptMatch, ...]:
    rows = connection.execute(
        """
        SELECT concepts.concept_id, concepts.name,
               concepts.verification_status, concepts.description,
               concepts.detailed_explanation, synonyms.term, equations.name
        FROM concepts
        LEFT JOIN synonyms ON synonyms.concept_id = concepts.concept_id
        LEFT JOIN equations ON equations.concept_id = concepts.concept_id
        ORDER BY concepts.concept_id, synonyms.term
        """
    ).fetchall()
    documents: dict[int, list[str]] = defaultdict(list)
    document_terms: dict[int, set[str]] = defaultdict(set)
    labels: dict[int, set[str]] = defaultdict(set)
    details: dict[int, tuple[str, str]] = {}
    for (
        concept_id,
        name,
        status,
        description,
        detailed_explanation,
        synonym,
        equation_name,
    ) in rows:
        details[concept_id] = (name, status)
        records = (
            name,
            description,
            detailed_explanation,
            synonym,
            equation_name,
        )
        for term in records:
            if term and term not in document_terms[concept_id]:
                document_terms[concept_id].add(term)
                documents[concept_id].append(term)
        labels[concept_id].update(
            term for term in (name, synonym, equation_name) if term
        )
    index = load_or_build_ranking_index(
        ranking_cache_path_for_connection(connection),
        "qualitative_concepts",
        documents,
        fingerprint_context=database_ranking_context(connection),
    )
    scored = rank_documents(text, documents, index=index)
    matches: dict[int, ConceptMatch] = {}
    for (
        concept_id,
        name,
        status,
        _description,
        _detailed_explanation,
        synonym,
        equation_name,
    ) in rows:
        for term in (name, synonym, equation_name):
            if term and _contains_phrase(text, term):
                current = matches.get(concept_id)
                if current is None or len(term) > len(current.matched_term):
                    matches[concept_id] = ConceptMatch(
                        concept_id=concept_id,
                        name=name,
                        matched_term=term,
                        verification_status=status,
                        score=scored.get(concept_id, (0.0, ()))[0],
                    )
    for concept_id, (score, matched_terms) in scored.items():
        if concept_id in matches:
            continue
        if not has_content_support(
            text,
            documents[concept_id],
            minimum_coverage=0.35,
            minimum_supported_terms=2,
        ):
            continue
        name, status = details[concept_id]
        matched_roots = {
            token.split("~", 1)[0] for token in matched_terms
        }
        matched_term = max(
            labels[concept_id],
            key=lambda term: (
                len(set(lexical_tokens(term)) & matched_roots),
                len(term),
                term.casefold(),
            ),
            default=name,
        )
        matches[concept_id] = ConceptMatch(
            concept_id=concept_id,
            name=name,
            matched_term=matched_term,
            verification_status=status,
            score=score,
        )
    return tuple(
        sorted(matches.values(), key=lambda item: (-item.score, item.concept_id))[:8]
    )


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

    documents: dict[int, list[str]] = defaultdict(list)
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
        documents[equation_id].extend(labels_by_equation[equation_id])
        documents[equation_id].extend(terms_by_equation[equation_id])
    scored = rank_documents(text, documents)
    matches = []
    for equation_id in labels_by_equation:
        name, status = details_by_equation[equation_id]
        labels = labels_by_equation[equation_id] | set(
            terms_by_equation[equation_id]
        )
        if equation_id in scored:
            score, matched = scored[equation_id]
            matches.append(
                EquationMatch(
                    equation_id=equation_id,
                    name=name,
                    score=score,
                    matched_terms=tuple(sorted(matched)),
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


def _classify_intents(text: str) -> tuple[IntentLabel, ...]:
    labels = []
    for name, cues in _INTENT_CUES.items():
        matched = tuple(
            cue for cue in cues if _contains_phrase(text, cue)
        )
        if matched:
            labels.append(
                IntentLabel(
                    name=name,
                    confidence=1.0,
                    matched_cues=matched,
                )
            )
    return tuple(labels)


def _classify_intent(
    text: str,
    labels: tuple[IntentLabel, ...] | None = None,
) -> str:
    labels = labels if labels is not None else _classify_intents(text)
    label_names = {label.name for label in labels}
    if "calculation" in label_names or text.startswith(
        ("how far", "how much", "how many")
    ):
        return "calculate"
    if "compare" in label_names:
        return "compare"
    if "identify" in label_names:
        return "identify_object"
    if "list" in label_names:
        return "list"
    if label_names.intersection({"define", "describe", "explain", "cause", "effect"}):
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
