from pathlib import Path

import pytest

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
