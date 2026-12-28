from pathlib import Path

import pytest

from astrosolver.curation import CurationJournal
from astrosolver.db.setup import connect, initialize
from astrosolver.ingestion.seed_loader import load_seed_directory
from astrosolver.retrieval import KnowledgeRetriever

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


def test_retrieval_returns_equations_variables_constants_and_source_locators(
    seeded_connection,
):
    result = KnowledgeRetriever(seeded_connection).retrieve(
        "Calculate the peak wavelength for a temperature of 6000 K."
    )
    equation = result.equations[0]
    assert equation.name == "Wien wavelength displacement law"
    assert equation.sources
    assert all(source.citation for source in equation.sources)
    constant = next(
        variable
        for variable in equation.variables
        if variable["constant_name"] == "Wien wavelength displacement constant"
    )
    assert constant["constant_value"] == "2.897771955e-3"
    assert constant["constant_unit"] == "meter * kelvin"

    located = KnowledgeRetriever(seeded_connection).retrieve(
        "What is the distance modulus?"
    )
    assert any(
        source.section
        for source in located.equations[0].sources
    )


def test_retrieval_returns_alias_resolved_object_and_distinct_components(
    seeded_connection,
):
    result = KnowledgeRetriever(seeded_connection).retrieve(
        "Compare M82 X-1 with M82 X-2."
    )
    assert {obj.primary_name for obj in result.objects} == {"M82 X-1", "M82 X-2"}
    for obj in result.objects:
        assert obj.sources
        assert all(source.citation for source in obj.sources)


def test_retrieval_keeps_decimal_strings_and_relationship_provenance(
    seeded_connection,
):
    result = KnowledgeRetriever(seeded_connection).retrieve(
        "Explain the relationship between M51 and NGC 5195."
    )
    assert result.objects
    assert any(obj.relationships for obj in result.objects)
    assert all(
        isinstance(measurement["value"], str)
        for obj in result.objects
        for measurement in obj.measurements
    )


def test_retrieval_includes_sourced_object_classifications(seeded_connection):
    result = KnowledgeRetriever(seeded_connection).retrieve("Describe M82.")
    m82 = next(obj for obj in result.objects if obj.primary_name == "M82")
    classification = next(
        association
        for association in m82.concept_associations
        if association.concept.name == "Starburst galaxy"
    )

    assert classification.relationship_type == "example"
    assert classification.source is not None
    assert classification.source.citation == (
        "NASA Hubble Messier Catalog: Messier 82"
    )
    assert classification.concept.description


def test_retrieval_returns_direct_sourced_concept_relationships(
    seeded_connection,
):
    source_id = seeded_connection.execute(
        "INSERT INTO sources (citation) VALUES (?)",
        ("Synthetic concept relationship source",),
    ).lastrowid
    concept_id = seeded_connection.execute(
        "SELECT concept_id FROM concepts WHERE name = ?",
        ("Stellar parallax",),
    ).fetchone()[0]
    related_id = seeded_connection.execute(
        "SELECT concept_id FROM concepts WHERE name = ?",
        ("Galaxy distance",),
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
            "Parallax measurements can be used to estimate distance.",
        ),
    )

    result = KnowledgeRetriever(seeded_connection).retrieve(
        "Explain stellar parallax."
    )
    parallax = next(
        concept
        for concept in result.concepts
        if concept.concept_id == concept_id
    )

    relationship, = parallax.relationships
    assert relationship.related_concept_name == "Galaxy distance"
    assert relationship.direction == "outgoing"
    assert relationship.relationship_type == "estimates"
    assert relationship.source.citation == (
        "Synthetic concept relationship source"
    )


def test_graph_inference_is_bounded_and_cites_every_taxonomy_premise(
    seeded_connection,
):
    source_id = seeded_connection.execute(
        "INSERT INTO sources (citation) VALUES (?)",
        ("Synthetic taxonomy evidence",),
    ).lastrowid
    subject_id = seeded_connection.execute(
        "SELECT concept_id FROM concepts WHERE name = ?",
        ("Stellar parallax",),
    ).fetchone()[0]
    middle_id = seeded_connection.execute(
        "INSERT INTO concepts (name) VALUES (?)",
        ("Synthetic intermediate class",),
    ).lastrowid
    target_id = seeded_connection.execute(
        "INSERT INTO concepts (name) VALUES (?)",
        ("Synthetic broad class",),
    ).lastrowid
    seeded_connection.execute(
        """
        UPDATE concepts SET verification_status = 'verified'
        WHERE concept_id IN (?, ?, ?)
        """,
        (subject_id, middle_id, target_id),
    )
    seeded_connection.executemany(
        """
        INSERT INTO concept_relationships (
            concept_id, related_concept_id, relationship_type, source_id
        ) VALUES (?, ?, ?, ?)
        """,
        (
            (subject_id, middle_id, "subclass-of", source_id),
            (middle_id, target_id, "is-a", source_id),
        ),
    )

    result = KnowledgeRetriever(seeded_connection).retrieve(
        "Explain stellar parallax."
    )

    inference, = (
        item
        for item in result.derived_inferences
        if item.subject == "Stellar parallax"
        and item.object == "Synthetic broad class"
    )
    assert inference.rule_name == "transitive_taxonomy_edge"
    assert len(inference.premises) == 2
    assert {
        premise.source.citation for premise in inference.premises
    } == {"Synthetic taxonomy evidence"}
    assert all(edge.hop_count <= 2 for edge in result.related_edges)


def test_only_explicitly_sourced_disagreement_edges_are_reported(
    seeded_connection,
):
    source_id = seeded_connection.execute(
        "INSERT INTO sources (citation) VALUES (?)",
        ("Synthetic disagreement report",),
    ).lastrowid
    concept_id = seeded_connection.execute(
        "SELECT concept_id FROM concepts WHERE name = ?",
        ("Stellar parallax",),
    ).fetchone()[0]
    related_id = seeded_connection.execute(
        "SELECT concept_id FROM concepts WHERE name = ?",
        ("Galaxy distance",),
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
            "contradicts",
            source_id,
            "A source explicitly reports a disagreement.",
        ),
    )

    result = KnowledgeRetriever(seeded_connection).retrieve(
        "Explain stellar parallax."
    )

    disagreement, = result.reported_disagreements
    assert disagreement.relationship_type == "contradicts"
    assert disagreement.source.citation == "Synthetic disagreement report"


def test_relevance_feedback_reranks_only_the_explicitly_rated_query(
    seeded_connection,
    tmp_path,
):
    query = "Explain stellar parallax and galaxy distance."
    journal_path = tmp_path / "curation.jsonl"
    CurationJournal(journal_path).record_feedback(
        query,
        "concept",
        "Galaxy distance",
        True,
    )

    result = KnowledgeRetriever(
        seeded_connection,
        journal_path=journal_path,
    ).retrieve(query)

    assert result.parsed_question.concept_matches[0].name == "Galaxy distance"
    unrelated = KnowledgeRetriever(
        seeded_connection,
        journal_path=journal_path,
    ).retrieve("Explain stellar parallax.")
    assert unrelated.parsed_question.concept_matches[0].name == (
        "Stellar parallax"
    )
