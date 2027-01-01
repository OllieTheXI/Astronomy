from pathlib import Path

import pytest

from astrosolver.db.setup import connect, initialize
from astrosolver.ingestion.seed_loader import load_seed_directory
from astrosolver.parser import (
    extract_quantities,
    normalize_text,
    normalize_unit,
    parse_question,
    tokenize,
)

SEED_DIRECTORY = Path(__file__).parents[1] / "data" / "seed"


@pytest.fixture
def seeded_connection():
    connection = connect(":memory:")
    initialize(connection)
    report = load_seed_directory(connection, SEED_DIRECTORY)
    assert not report.rolled_back
    assert not report.invalid_records
    try:
        yield connection
    finally:
        connection.close()


def test_tokenizer_preserves_original_spans_and_catalog_identifiers():
    text = "Find M82 X-1, at 3.2 × 10^6 parsecs."
    tokens = tokenize(text)
    catalog_token = next(token for token in tokens if token.text == "M82")
    assert text[catalog_token.start:catalog_token.end] == "M82"
    assert catalog_token.kind == "identifier"
    assert normalize_text("  Find\tM82   X-1 ") == "find m82 x-1"


def test_quantity_extraction_keeps_decimal_text_and_normalizes_units():
    quantities = extract_quantities(
        "A star has radius 1.2300 solar radii and lies 3.2 × 10^6 parsecs away."
    )
    assert [(item.raw_value, item.value) for item in quantities] == [
        ("1.2300", "1.2300"),
        ("3.2 × 10^6", "3.2e6"),
    ]
    assert [item.normalized_unit for item in quantities] == [
        "solar_radius",
        "parsec",
    ]
    assert quantities[0].raw_unit == "solar radii"
    assert quantities[1].raw_unit == "parsecs"


def test_quantity_extractor_flags_ambiguous_unit_and_leaves_unknown_unit():
    ambiguous, unrecognized = extract_quantities("The value is 5 m; use 7 furlongs.")
    assert ambiguous.normalized_unit is None
    assert ambiguous.ambiguity
    assert ambiguous.unit_candidates == ("meter", "magnitude")
    assert unrecognized.normalized_unit is None
    assert unrecognized.raw_unit is None


def test_unit_normalization_respects_kelvin_case_and_reports_ambiguous_k():
    assert normalize_unit("K").unit == "kelvin"
    assert normalize_unit("k").ambiguous
    assert normalize_unit("km/s").unit == "kilometer / second"


def test_parser_matches_sourced_equation_and_infers_single_requested_target(
    seeded_connection,
):
    parsed = parse_question(
        seeded_connection,
        "Calculate the peak wavelength for a temperature of 6000 K.",
    )
    assert parsed.intent == "calculate"
    assert parsed.equation_matches[0].name == "Wien wavelength displacement law"
    assert parsed.target_symbol == "lambda_peak"
    assert parsed.quantities[0].normalized_unit == "kelvin"
    assert not parsed.ambiguities


def test_parser_matches_concept_and_distance_equation_without_guessing_target(
    seeded_connection,
):
    parsed = parse_question(
        seeded_connection,
        "What is the distance modulus?",
    )
    assert parsed.intent == "explain"
    assert any(match.name == "Galaxy distance" for match in parsed.concept_matches)
    assert parsed.equation_matches[0].name == "Distance modulus"


def test_parser_extracts_primary_compound_noun_chunks(seeded_connection):
    parsed = parse_question(seeded_connection, "What is a Dyson sphere?")

    assert parsed.primary_noun_chunks == ("Dyson sphere",)
    assert parsed.target_symbol is None


@pytest.mark.parametrize(
    "question",
    (
        "Why does stellar parallax measure distance?",
        "How does stellar parallax work?",
        "What causes a starburst galaxy to form?",
    ),
)
def test_parser_classifies_qualitative_questions_as_explanations(
    seeded_connection,
    question,
):
    parsed = parse_question(seeded_connection, question)

    assert parsed.intent == "explain"


def test_parser_handles_host_and_component_names_without_prefix_false_match(
    seeded_connection,
):
    parsed = parse_question(
        seeded_connection,
        "Compare M82 X-1 with M82 X-2.",
    )
    assert parsed.intent == "compare"
    assert {match.primary_name for match in parsed.object_matches} == {
        "M82 X-1",
        "M82 X-2",
    }
    assert any("multiple astronomical objects" in item for item in parsed.ambiguities)


def test_parser_extracts_fact_property_and_comparison_intent(seeded_connection):
    parsed = parse_question(
        seeded_connection,
        "Compare how heavy Andromeda Galaxy vs M82",
    )

    assert parsed.fact_lookup_intent.object_names == [
        "Andromeda Galaxy",
        "M82",
    ]
    assert parsed.fact_lookup_intent.property_name == "mass"
    assert parsed.fact_lookup_intent.is_comparison
    assert parsed.object_names == parsed.fact_lookup_intent.object_names
    assert parsed.property_name == "mass"
    assert parsed.is_comparison


def test_parser_returns_no_match_for_unknown_phrasing(seeded_connection):
    parsed = parse_question(seeded_connection, "Please contemplate a quasar.")
    assert parsed.intent == "unknown"
    assert parsed.object_matches == ()
    assert parsed.concept_matches == ()
    assert parsed.equation_matches == ()
    assert parsed.target_symbol is None


def test_parser_fuzzy_matches_typos_and_keeps_stable_record_order(
    seeded_connection,
):
    parsed = parse_question(seeded_connection, "Explain stellr paralax.")

    assert parsed.concept_matches
    assert parsed.concept_matches[0].name == "Stellar parallax"
    assert parsed.concept_matches[0].score > 0


def test_parser_returns_multiple_intent_labels_without_a_model(
    seeded_connection,
):
    parsed = parse_question(
        seeded_connection,
        "Why does M82 brighten and how do its spectra compare?",
    )

    assert parsed.intent == "compare"
    assert {label.name for label in parsed.intent_labels} >= {
        "explain",
        "compare",
    }
    assert all(0.0 <= label.confidence <= 1.0 for label in parsed.intent_labels)


def test_parser_rejects_non_string_questions(seeded_connection):
    with pytest.raises(TypeError, match="question text must be a string"):
        parse_question(seeded_connection, None)
