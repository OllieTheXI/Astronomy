import sqlite3

import pytest

from astrosolver.db.repository import (
    ConstraintViolationError,
    DuplicateRecordError,
    InvalidReferenceError,
    RecordNotFoundError,
    Repository,
    RepositoryConfigurationError,
)
from astrosolver.db.setup import connect, initialize


@pytest.fixture
def repository():
    connection = connect(":memory:")
    initialize(connection)
    instance = Repository(connection)
    try:
        yield instance
    finally:
        connection.close()


def _source(repository, citation="test source"):
    return repository.create_source(citation)


def _concept(repository, name="test concept", source_id=None):
    return repository.create_concept(name, source_id=source_id)


def _equation(repository, concept_id, source_id, name="test equation"):
    return repository.create_equation(
        concept_id,
        source_id,
        name,
        "test expression",
    )


def _constant(repository, concept_id, source_id):
    return repository.create_constant(
        concept_id,
        source_id,
        "test constant",
        "test_constant",
        "12.3400",
        "dimensionless",
    )


def test_source_crud_and_duplicate_or_missing_errors(repository):
    source = repository.create_source(
        "test citation",
        doi="10.0000/example",
        url="https://example.invalid",
        published_year=2025,
    )
    assert repository.get_source(source.source_id) == source
    assert repository.list_sources() == [source]

    updated = repository.update_source(
        source.source_id,
        citation="updated citation",
        doi=None,
        url=None,
        published_year=None,
    )
    assert updated.citation == "updated citation"
    assert updated.doi is None

    with pytest.raises(DuplicateRecordError):
        repository.create_source("updated citation")
    with pytest.raises(RecordNotFoundError):
        repository.get_source(999)
    with pytest.raises(RecordNotFoundError):
        repository.update_source(999, citation="missing source")
    with pytest.raises(RecordNotFoundError):
        repository.delete_source(999)

    repository.delete_source(source.source_id)
    assert repository.list_sources() == []


def test_concept_and_synonym_crud(repository):
    source = _source(repository)
    concept = _concept(repository, source_id=source.source_id)
    assert repository.get_concept(concept.concept_id) == concept
    assert repository.list_concepts() == [concept]

    updated_concept = repository.update_concept(
        concept.concept_id,
        name="updated concept",
        description="A test description",
        source_id=source.source_id,
    )
    assert updated_concept.name == "updated concept"
    with pytest.raises(DuplicateRecordError):
        _concept(repository, "UPDATED CONCEPT")

    synonym = repository.create_synonym(
        concept.concept_id,
        "test alias",
        source_id=source.source_id,
    )
    assert repository.get_synonym(synonym.synonym_id) == synonym
    assert repository.list_synonyms() == [synonym]
    updated_synonym = repository.update_synonym(
        synonym.synonym_id,
        concept_id=concept.concept_id,
        term="updated alias",
        source_id=None,
    )
    assert updated_synonym.term == "updated alias"
    assert updated_synonym.source_id is None

    with pytest.raises(DuplicateRecordError):
        repository.create_synonym(concept.concept_id, "UPDATED ALIAS")
    with pytest.raises(InvalidReferenceError):
        repository.create_synonym(999, "unknown concept alias")
    with pytest.raises(InvalidReferenceError):
        repository.create_concept("unknown source concept", source_id=999)
    with pytest.raises(RecordNotFoundError):
        repository.get_synonym(999)

    repository.delete_synonym(synonym.synonym_id)
    repository.delete_concept(concept.concept_id)
    with pytest.raises(RecordNotFoundError):
        repository.get_concept(concept.concept_id)


def test_constant_crud_preserves_decimal_strings(repository):
    source = _source(repository)
    concept = _concept(repository)
    constant = repository.create_constant(
        concept.concept_id,
        source.source_id,
        "test decimal",
        "test_constant",
        "1.230000",
        "meter",
        uncertainty="0.00100",
        primary_source_page="7",
        primary_source_chapter="2",
        primary_source_section="2.4",
    )
    assert constant.value == "1.230000"
    assert constant.uncertainty == "0.00100"
    assert repository.get_constant(constant.constant_id) == constant
    assert repository.list_constants() == [constant]

    updated = repository.update_constant(
        constant.constant_id,
        concept_id=concept.concept_id,
        primary_source_id=source.source_id,
        name="updated decimal",
        symbol="test_constant",
        value="9.87654321098765432100",
        unit="centimeter",
        uncertainty="0",
    )
    assert updated.value == "9.87654321098765432100"
    assert updated.uncertainty == "0"

    with pytest.raises(TypeError, match="decimal string"):
        repository.create_constant(
            concept.concept_id,
            source.source_id,
            "float value",
            "float_constant",
            1.25,
            "dimensionless",
        )
    with pytest.raises(ValueError, match="valid decimal string"):
        repository.create_constant(
            concept.concept_id,
            source.source_id,
            "invalid value",
            "invalid_constant",
            "not a number",
            "dimensionless",
        )
    with pytest.raises(ValueError, match="non-negative"):
        repository.update_constant(
            constant.constant_id,
            concept_id=concept.concept_id,
            primary_source_id=source.source_id,
            name="negative uncertainty",
            symbol="test_constant",
            value="1",
            unit="dimensionless",
            uncertainty="-0.1",
        )

    repository.delete_constant(constant.constant_id)
    with pytest.raises(RecordNotFoundError):
        repository.get_constant(constant.constant_id)


def test_equation_and_variable_crud(repository):
    source = _source(repository)
    concept = _concept(repository)
    constant = _constant(repository, concept.concept_id, source.source_id)
    equation = repository.create_equation(
        concept.concept_id,
        source.source_id,
        "test equation",
        "test expression",
        description="Initial description",
        primary_source_page="10",
        primary_source_chapter="3",
        primary_source_section="3.1",
    )
    assert repository.get_equation(equation.equation_id) == equation
    assert repository.list_equations() == [equation]

    updated_equation = repository.update_equation(
        equation.equation_id,
        concept_id=concept.concept_id,
        primary_source_id=source.source_id,
        name="updated equation",
        formula="updated expression",
        description=None,
    )
    assert updated_equation.name == "updated equation"
    assert updated_equation.description is None

    variable = repository.create_variable(
        equation.equation_id,
        "x",
        "test variable",
        constant_id=constant.constant_id,
        description="Initial variable",
        unit="meter",
    )
    assert repository.get_variable(variable.variable_id) == variable
    assert repository.list_variables() == [variable]
    updated_variable = repository.update_variable(
        variable.variable_id,
        equation_id=equation.equation_id,
        symbol="X",
        name="updated variable",
        constant_id=None,
        description=None,
        unit=None,
    )
    assert updated_variable.symbol == "X"
    assert updated_variable.constant_id is None

    repository.delete_variable(variable.variable_id)
    repository.delete_equation(equation.equation_id)
    with pytest.raises(RecordNotFoundError):
        repository.get_equation(equation.equation_id)
    with pytest.raises(RecordNotFoundError):
        repository.get_variable(variable.variable_id)


def test_equation_and_constant_source_association_crud(repository):
    primary_source = _source(repository, "primary source")
    additional_source = _source(repository, "additional source")
    replacement_source = _source(repository, "replacement source")
    concept = _concept(repository)
    equation = _equation(repository, concept.concept_id, primary_source.source_id)
    constant = _constant(repository, concept.concept_id, primary_source.source_id)

    equation_source = repository.create_equation_source(
        equation.equation_id,
        additional_source.source_id,
        source_role="derivation",
        page="12-13",
        chapter="4",
        section="4.2",
    )
    assert repository.get_equation_source(equation_source.equation_source_id) == (
        equation_source
    )
    assert repository.list_equation_sources() == [equation_source]
    updated_equation_source = repository.update_equation_source(
        equation_source.equation_source_id,
        equation_id=equation.equation_id,
        source_id=replacement_source.source_id,
        source_role="verification",
        page="20",
        chapter="5",
        section="5.1",
    )
    assert updated_equation_source.source_id == replacement_source.source_id
    with pytest.raises(DuplicateRecordError):
        repository.create_equation_source(
            equation.equation_id,
            replacement_source.source_id,
            source_role="verification",
            page="20",
            chapter="5",
            section="5.1",
        )

    constant_source = repository.create_constant_source(
        constant.constant_id,
        additional_source.source_id,
        page="9",
        chapter="2",
        section="2.3",
    )
    assert repository.get_constant_source(constant_source.constant_source_id) == (
        constant_source
    )
    assert repository.list_constant_sources() == [constant_source]
    updated_constant_source = repository.update_constant_source(
        constant_source.constant_source_id,
        constant_id=constant.constant_id,
        source_id=replacement_source.source_id,
        source_role="verification",
        page="11",
        chapter="6",
        section="6.2",
    )
    assert updated_constant_source.page == "11"

    with pytest.raises(InvalidReferenceError):
        repository.create_equation_source(equation.equation_id, 999)
    with pytest.raises(InvalidReferenceError):
        repository.create_constant_source(constant.constant_id, 999)
    with pytest.raises(RecordNotFoundError):
        repository.get_equation_source(999)
    with pytest.raises(RecordNotFoundError):
        repository.get_constant_source(999)

    repository.delete_equation_source(equation_source.equation_source_id)
    repository.delete_constant_source(constant_source.constant_source_id)
    assert repository.list_equation_sources() == []
    assert repository.list_constant_sources() == []


def test_invalid_references_and_deletion_policies(repository):
    source = _source(repository)
    concept = _concept(repository)

    with pytest.raises(InvalidReferenceError):
        repository.create_constant(
            concept.concept_id,
            999,
            "unknown source constant",
            "unknown_source",
            "1",
            "dimensionless",
        )
    with pytest.raises(InvalidReferenceError):
        repository.create_equation(concept.concept_id, 999, "bad source", "x")
    with pytest.raises(InvalidReferenceError):
        repository.create_variable(999, "x", "bad equation")

    equation = _equation(repository, concept.concept_id, source.source_id)
    constant = _constant(repository, concept.concept_id, source.source_id)
    with pytest.raises(InvalidReferenceError):
        repository.create_variable(
            equation.equation_id,
            "j",
            "unknown constant variable",
            constant_id=999,
        )
    variable = repository.create_variable(
        equation.equation_id,
        "k",
        "constant-backed variable",
        constant_id=constant.constant_id,
    )

    with pytest.raises(InvalidReferenceError):
        repository.delete_constant(constant.constant_id)
    with pytest.raises(InvalidReferenceError):
        repository.delete_source(source.source_id)

    repository.delete_equation(equation.equation_id)
    with pytest.raises(RecordNotFoundError):
        repository.get_variable(variable.variable_id)


def test_repository_transaction_commits_or_rolls_back_related_writes(repository):
    with repository.transaction():
        source = repository.create_source("committed source")
        concept = repository.create_concept(
            "committed concept",
            source_id=source.source_id,
        )
        equation = repository.create_equation(
            concept.concept_id,
            source.source_id,
            "committed equation",
            "test expression",
        )
        repository.create_variable(
            equation.equation_id,
            "x",
            "committed variable",
        )

    assert len(repository.list_sources()) == 1
    assert len(repository.list_concepts()) == 1
    assert len(repository.list_equations()) == 1
    assert len(repository.list_variables()) == 1

    with pytest.raises(RuntimeError, match="abort transaction"):
        with repository.transaction():
            rolled_back_source = repository.create_source("rolled back source")
            repository.create_concept(
                "rolled back concept",
                source_id=rolled_back_source.source_id,
            )
            raise RuntimeError("abort transaction")

    assert [source.citation for source in repository.list_sources()] == [
        "committed source"
    ]
    assert [concept.name for concept in repository.list_concepts()] == [
        "committed concept"
    ]


def test_repository_requires_initialized_foreign_key_enabled_connection():
    connection = sqlite3.connect(":memory:")
    try:
        with pytest.raises(RepositoryConfigurationError, match="foreign keys"):
            Repository(connection)
    finally:
        connection.close()


def test_database_constraints_are_reported_with_domain_errors(repository):
    with pytest.raises(ConstraintViolationError):
        repository.create_source("   ")

    with pytest.raises(RecordNotFoundError):
        repository.delete_equation_source(999)


def test_extended_scientific_metadata_and_variable_symbol_case(repository):
    source = _source(repository)
    concept = repository.create_concept(
        "scientific concept",
        source_id=source.source_id,
        category="stellar astronomy",
        detailed_explanation="Sourced context",
        verification_status="partially_verified",
    )
    assert concept.category == "stellar astronomy"
    assert concept.verification_status == "partially_verified"
    updated_concept = repository.update_concept(
        concept.concept_id,
        name="updated scientific concept",
        source_id=source.source_id,
        category="astrophysics",
        verification_status="verified",
    )
    assert updated_concept.category == "astrophysics"
    assert updated_concept.verification_status == "verified"

    constant = repository.create_constant(
        concept.concept_id,
        source.source_id,
        "test exact constant",
        "k_test",
        "1.2300",
        "dimensionless",
        constant_type="defined",
        description="A test constant",
        precision_status="exact",
    )
    assert constant.constant_type == "defined"
    assert constant.precision_status == "exact"

    equation = repository.create_equation(
        concept.concept_id,
        source.source_id,
        "case-sensitive symbols",
        "M = m + c",
        expression="M = m + c",
        assumptions="No hidden assumptions",
        validity_conditions="Test-only",
        verification_status="verified",
    )
    uppercase = repository.create_variable(
        equation.equation_id,
        "M",
        "uppercase variable",
        definition="Uppercase symbol",
        role="output",
        can_be_unknown=0,
    )
    lowercase = repository.create_variable(
        equation.equation_id,
        "m",
        "lowercase variable",
        definition="Lowercase symbol",
        role="input",
    )
    assert equation.expression == "M = m + c"
    assert equation.verification_status == "verified"
    assert uppercase.symbol == "M"
    assert uppercase.role == "output"
    assert uppercase.can_be_unknown == 0
    assert lowercase.symbol == "m"

    with pytest.raises(DuplicateRecordError):
        repository.create_variable(equation.equation_id, "M", "duplicate symbol")
