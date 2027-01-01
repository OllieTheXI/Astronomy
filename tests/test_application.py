from pathlib import Path

import pytest

from astrosolver.application import AstroSolverService
from astrosolver.curation import CurationJournal
from astrosolver.db.setup import connect, initialize
from astrosolver.ingestion.seed_loader import load_seed_directory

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


def test_service_returns_source_backed_knowledge_for_explanation(
    seeded_connection,
):
    response = AstroSolverService(seeded_connection).answer(
        "What is the distance modulus?"
    )
    assert response.status == "knowledge"
    assert response.calculation is None
    assert response.knowledge.equations[0].name == "Distance modulus"
    assert response.knowledge.equations[0].sources
    assert response.solver_suggestion is not None
    assert response.solver_suggestion.equation_name == "Distance modulus"


def test_qualitative_solver_suggestion_prefills_only_explicit_checked_values(
    seeded_connection,
):
    response = AstroSolverService(seeded_connection).answer(
        "Explain the distance modulus with m=8 and M=3."
    )

    suggestion = response.solver_suggestion
    assert suggestion is not None
    assert suggestion.known_values == {
        "m": {"value": "8", "unit": "dimensionless"},
        "M": {"value": "3", "unit": "dimensionless"},
    }
    assert "d" in suggestion.target_symbols

    invalid = AstroSolverService(seeded_connection).answer(
        "Explain the distance modulus with d=3 second."
    )
    assert invalid.solver_suggestion is not None
    assert "d" not in invalid.solver_suggestion.known_values
    assert any("incompatible" in note for note in invalid.solver_suggestion.notes)


def test_service_builds_cited_qualitative_answer_from_concept_records(
    seeded_connection,
):
    source_id = seeded_connection.execute(
        "INSERT INTO sources (citation) VALUES (?)",
        ("Synonym vocabulary only",),
    ).lastrowid
    concept_id = seeded_connection.execute(
        "SELECT concept_id FROM concepts WHERE name = ?",
        ("Starburst galaxy",),
    ).fetchone()[0]
    seeded_connection.execute(
        "INSERT INTO synonyms (concept_id, term, source_id) VALUES (?, ?, ?)",
        (concept_id, "starburst vocabulary", source_id),
    )

    response = AstroSolverService(seeded_connection).answer(
        "Why is a starburst galaxy an intense episode of star formation?"
    )

    assert response.status == "knowledge"
    assert response.qualitative_answer is not None
    assert "Source-backed explanation:" in response.qualitative_answer
    assert "Starburst galaxy" in response.qualitative_answer
    assert "NASA Hubble Messier Catalog: Messier 82" in response.qualitative_answer
    assert "partially_verified" not in response.qualitative_answer
    assert "Synonym vocabulary only" not in response.qualitative_answer


def test_service_reports_missing_qualitative_evidence_without_guessing(
    seeded_connection,
):
    response = AstroSolverService(seeded_connection).answer(
        "Why are quasars blue?"
    )

    assert response.status == "abstain"
    assert response.abstention_context is not None
    assert response.qualitative_answer == (
        "I am missing verified data on quasar, blue, but I do have information "
        "on no matching concepts."
    )


def test_service_abstains_when_matched_topic_does_not_support_requested_details(
    seeded_connection,
):
    response = AstroSolverService(seeded_connection).answer(
        "What color is the sound inside a black hole?"
    )

    assert response.status == "abstain"
    assert response.abstention_context is not None
    assert response.qualitative_answer is not None
    assert response.qualitative_answer.startswith("I am missing verified data")
    assert "Ultraluminous X-ray Sources in M82 Galaxy" not in (
        response.qualitative_answer
    )


def test_comparison_abstains_when_one_core_concept_is_unknown(
    seeded_connection,
):
    response = AstroSolverService(seeded_connection).answer(
        "Compare an H-R diagram to a Dyson sphere"
    )

    assert response.status == "abstain"
    assert response.abstention_context is not None
    assert "Hertzsprung-Russell diagram" in (
        response.abstention_context.recognized_pieces
    )
    assert response.abstention_context.missing_pieces == ("Dyson sphere",)
    assert "Uniform-sphere free-fall time" not in (
        response.abstention_context.recognized_pieces
    )
    assert response.abstention_context.solver_handoff is None


@pytest.mark.parametrize(
    ("question", "missing_chunk"),
    (
        ("What is a Dyson sphere?", "Dyson sphere"),
        ("What is the color of a Dyson sphere?", "Dyson sphere"),
        ("What is a fake black hole?", "fake black hole"),
        ("Does a Dyson sphere exist?", "Dyson sphere"),
        ("I found a Dyson sphere.", "Dyson sphere"),
        ("Explain a black hole and a Dyson sphere.", "Dyson sphere"),
        ("Define a Hot Jupiter.", "Hot Jupiter"),
        ("What is a red dwarf?", "red dwarf"),
    ),
)
def test_service_abstains_on_unknown_compound_entities(
    seeded_connection,
    question,
    missing_chunk,
):
    response = AstroSolverService(seeded_connection).answer(question)

    assert response.status == "abstain"
    assert response.abstention_context is not None
    assert missing_chunk in response.abstention_context.missing_pieces


def test_service_logs_unanswered_questions_to_local_curation_journal(tmp_path):
    database_path = tmp_path / "offline.db"
    connection = connect(database_path)
    initialize(connection)
    try:
        service = AstroSolverService(connection)
        service.answer("Why are quasars blue?")
        service.answer("Why are quasars blue?")
        journal = CurationJournal(
            tmp_path / "offline.db.curation.jsonl"
        )

        gap, = journal.list_gaps()
        assert gap.query == "Why are quasars blue?"
        assert gap.count == 2
    finally:
        connection.close()


def test_service_hides_raw_verification_tag_for_human_approved_claim(
    seeded_connection,
    tmp_path,
):
    journal = CurationJournal(tmp_path / "curation.jsonl")
    journal.record_claim(
        subject="Stellar parallax",
        text="A parallax measurement supports a geometric distance estimate.",
        source_citation=(
            "OpenStax, Astronomy 2e, Section 19.2: Surveying the Stars"
        ),
        source_url="https://openstax.org/books/astronomy-2e/pages/"
        "19-2-surveying-the-stars",
        section="Parallax",
    )

    response = AstroSolverService(
        seeded_connection,
        journal_path=tmp_path / "curation.jsonl",
    ).answer("Explain stellar parallax.")

    assert response.qualitative_answer is not None
    assert "Human-approved claim for Stellar parallax" in (
        response.qualitative_answer
    )
    assert "Verification: unverified" not in response.qualitative_answer
    assert "OpenStax, Astronomy 2e, Section 19.2" in (
        response.qualitative_answer
    )


def test_service_includes_cited_excerpt_from_indexed_source_page(
    seeded_connection,
):
    source_id = seeded_connection.execute(
        "INSERT INTO sources (citation) VALUES (?)",
        ("Synthetic indexed explanation",),
    ).lastrowid
    seeded_connection.execute(
        """
        INSERT INTO source_documents (
            document_key, source_id, title, filename, reuse_status,
            extraction_status
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            "synthetic-qualitative-source",
            source_id,
            "Synthetic qualitative source",
            "synthetic.pdf",
            "permitted",
            "indexed",
        ),
    )
    seeded_connection.execute(
        """
        INSERT INTO source_pages (
            document_key, page_number, section_locator, page_text
        ) VALUES (?, ?, ?, ?)
        """,
        (
            "synthetic-qualitative-source",
            12,
            "Stellar populations",
            "Starburst galaxy observations show intense star formation "
            "heating interstellar dust.",
        ),
    )

    response = AstroSolverService(seeded_connection).answer(
        "Explain starburst galaxy properties."
    )

    assert response.qualitative_answer is not None
    assert "Indexed source excerpts:" in response.qualitative_answer
    assert "Synthetic indexed explanation, p. 12" in response.qualitative_answer


def test_service_uses_sourced_object_classification_in_explanation(
    seeded_connection,
):
    response = AstroSolverService(seeded_connection).answer("Describe M82.")

    assert response.qualitative_answer is not None
    assert "M82 --example--> Starburst galaxy" in response.qualitative_answer
    assert "NASA Hubble Messier Catalog: Messier 82" in response.qualitative_answer


def test_service_compares_objects_with_sourced_qualitative_notes(
    seeded_connection,
):
    response = AstroSolverService(seeded_connection).answer(
        "Compare M31 and M82."
    )

    assert response.status == "comparison"
    assert response.qualitative_answer is not None
    assert "Source-backed comparison notes:" in response.qualitative_answer
    assert "Andromeda Galaxy" in response.qualitative_answer
    assert "M82" in response.qualitative_answer
    assert "Starburst galaxy" in response.qualitative_answer


def test_service_adds_direct_relationship_as_a_cited_reasoning_step(
    seeded_connection,
):
    source_id = seeded_connection.execute(
        "INSERT INTO sources (citation) VALUES (?)",
        ("Synthetic sourced relationship",),
    ).lastrowid
    concept_id = seeded_connection.execute(
        "SELECT concept_id FROM concepts WHERE name = ?",
        ("Stellar parallax",),
    ).fetchone()[0]
    related_id = seeded_connection.execute(
        "SELECT concept_id FROM concepts WHERE name = ?",
        ("Galaxy distance",),
    ).fetchone()[0]
    next_id = seeded_connection.execute(
        "SELECT concept_id FROM concepts WHERE name = ?",
        ("Starburst galaxy",),
    ).fetchone()[0]
    seeded_connection.execute(
        """
        INSERT INTO concept_relationships (
            concept_id, related_concept_id, relationship_type, source_id,
            description
        ) VALUES (?, ?, ?, ?, ?)
        """,
        (
            concept_id,
            related_id,
            "estimates",
            source_id,
            "A measured parallax can support a distance estimate.",
        ),
    )
    seeded_connection.execute(
        """
        INSERT INTO concept_relationships (
            concept_id, related_concept_id, relationship_type, source_id,
            description
        ) VALUES (?, ?, ?, ?, ?)
        """,
        (
            related_id,
            next_id,
            "unrelated next-hop test",
            source_id,
            "This second edge must not be inferred transitively.",
        ),
    )

    response = AstroSolverService(seeded_connection).answer(
        "Explain stellar parallax."
    )

    assert response.qualitative_answer is not None
    assert "Sourced relationship: Stellar parallax --estimates--> Galaxy distance." in (
        response.qualitative_answer
    )
    assert "Synthetic sourced relationship" in response.qualitative_answer
    assert "Derived inference (explicit rule, cited premises)" not in (
        response.qualitative_answer
    )
    assert "Related context (not itself a direct answer)" in (
        response.qualitative_answer
    )
    assert "Starburst galaxy" in response.qualitative_answer


def test_service_searches_indexed_pages_by_question_keywords(
    seeded_connection,
):
    source_id = seeded_connection.execute(
        "INSERT INTO sources (citation) VALUES (?)",
        ("Synthetic keyword source",),
    ).lastrowid
    seeded_connection.execute(
        """
        INSERT INTO source_documents (
            document_key, source_id, title, filename, reuse_status,
            extraction_status
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            "synthetic-keyword-source",
            source_id,
            "Synthetic keyword source",
            "synthetic-keywords.pdf",
            "permitted",
            "indexed",
        ),
    )
    seeded_connection.execute(
        """
        INSERT INTO source_pages (document_key, page_number, page_text)
        VALUES (?, ?, ?)
        """,
        (
            "synthetic-keyword-source",
            4,
            "Dust grains absorb starlight and re-emit the energy at infrared "
            "wavelengths.",
        ),
    )

    response = AstroSolverService(seeded_connection).answer(
        "Why does dust re-emit infrared light?"
    )

    assert response.qualitative_answer is not None
    assert "Synthetic keyword source, p. 4" in response.qualitative_answer
    assert "infrared" in response.qualitative_answer


def test_service_calculates_only_with_explicit_values_and_unambiguous_target(
    seeded_connection,
):
    response = AstroSolverService(seeded_connection).answer(
        "Calculate the distance from apparent magnitude and absolute magnitude.",
        known_values={"m": ("8", "dimensionless"), "M": ("3", "dimensionless")},
    )
    assert response.status == "calculated"
    assert response.calculation is not None
    assert response.calculation.target_symbol == "d"
    assert response.calculation.final_unit == "parsec"
    assert response.calculation.source_citations
    assert response.calculation_context is not None
    assert "Formula provenance" in response.calculation_context
    assert "Validity regime" in response.calculation_context


def test_service_requests_missing_values_and_target_instead_of_guessing(
    seeded_connection,
):
    service = AstroSolverService(seeded_connection)
    missing_target = service.answer("Calculate the distance modulus.")
    assert missing_target.status == "clarification_required"
    assert missing_target.calculation is None

    missing_values = service.answer(
        "Calculate distance using parallax.",
        target_variable="d",
    )
    assert missing_values.status == "missing_information"
    assert missing_values.calculation is not None
    assert missing_values.calculation.missing_variables


def test_service_rejects_an_equation_not_matched_to_the_question(
    seeded_connection,
):
    with pytest.raises(ValueError, match="not among the matched"):
        AstroSolverService(seeded_connection).answer(
            "Calculate the distance modulus.",
            equation_id=999,
        )


def test_service_requires_opt_in_for_unverified_equations(seeded_connection):
    equation_id = seeded_connection.execute(
        "SELECT equation_id FROM equations WHERE name = ?",
        ("Inverse-square luminosity and flux",),
    ).fetchone()[0]
    service = AstroSolverService(seeded_connection)
    with pytest.raises(ValueError, match="is unverified"):
        service.answer(
            "Calculate flux from luminosity and distance.",
            equation_id=equation_id,
            target_variable="F",
            known_values={"L": ("100", "watt"), "d": ("2", "meter")},
        )

    response = service.answer(
        "Calculate flux from luminosity and distance.",
        equation_id=equation_id,
        target_variable="F",
        known_values={"L": ("100", "watt"), "d": ("2", "meter")},
        allow_unverified=True,
    )
    assert response.status == "calculated"
    assert response.calculation is not None
    assert response.calculation.verification_status == "unverified"
    assert any("experimental use" in warning for warning in response.calculation.warnings)
