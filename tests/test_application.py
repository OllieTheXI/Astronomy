from pathlib import Path

import pytest

from astrosolver.application import AstroSolverService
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
