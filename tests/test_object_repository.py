import pytest

from astrosolver.db.object_repository import ObjectRepository
from astrosolver.db.repository import (
    ConstraintViolationError,
    DuplicateRecordError,
    InvalidReferenceError,
    RecordNotFoundError,
)
from astrosolver.db.setup import connect, initialize


@pytest.fixture
def repository():
    connection = connect(":memory:")
    initialize(connection)
    instance = ObjectRepository(connection)
    try:
        yield instance
    finally:
        connection.close()


def _source(repository, citation="object repository source"):
    return repository.create_source(citation)


def _concept(repository, name="object repository concept", source_id=None):
    return repository.create_concept(name, source_id=source_id)


def _equation(repository, concept_id, source_id):
    return repository.create_equation(
        concept_id,
        source_id,
        "object repository equation",
        "x = y",
    )


def test_object_crud_name_lookup_and_coordinate_validation(repository):
    obj = repository.create_object(
        "Vega",
        "star",
        subtype="A-type main-sequence",
        constellation="Lyra",
        ra="279.23473479",
        dec="38.78368896",
        distance_value="7.6780",
        distance_unit="pc",
        distance_uncertainty="0.0120",
    )
    assert repository.get_object(obj.object_id) == obj
    assert repository.list_objects() == [obj]
    assert obj.distance_value == "7.6780"
    assert repository.find_objects_by_name("VEGA") == [obj]

    updated = repository.update_object(
        obj.object_id,
        primary_name="Vega A",
        object_type="star",
        ra="0",
        dec="-90",
        distance_value=None,
        distance_unit=None,
    )
    assert updated.primary_name == "Vega A"
    assert updated.ra == "0"
    assert updated.dec == "-90"
    assert updated.distance_value is None
    assert repository.find_objects_by_name("vega a") == [updated]

    with pytest.raises(DuplicateRecordError):
        repository.create_object("VEGA A", "star")
    with pytest.raises(RecordNotFoundError):
        repository.get_object(999)
    with pytest.raises(RecordNotFoundError):
        repository.update_object(999, primary_name="missing", object_type="star")
    with pytest.raises(ValueError, match="ra must be less than"):
        repository.create_object("Invalid RA", "star", ra="360")
    with pytest.raises(ValueError, match="dec is outside"):
        repository.create_object("Invalid Dec", "star", dec="90.0001")
    with pytest.raises(ValueError, match="valid decimal string"):
        repository.create_object("Invalid Decimal", "star", redshift="unknown")
    with pytest.raises(ConstraintViolationError):
        repository.create_object(
            "Incomplete distance", "star", distance_value="1.0"
        )

    repository.delete_object(updated.object_id)
    with pytest.raises(RecordNotFoundError):
        repository.get_object(updated.object_id)


def test_alias_crud_supports_ambiguous_names_without_picking_a_match(repository):
    first = repository.create_object("M31", "galaxy")
    second = repository.create_object("NGC 224", "galaxy")
    alias_one = repository.create_object_alias(
        first.object_id, "Andromeda Galaxy", "common name"
    )
    alias_two = repository.create_object_alias(
        second.object_id, "Andromeda Galaxy", "catalog name"
    )
    assert repository.get_object_alias(alias_one.alias_id) == alias_one
    assert repository.list_object_aliases() == [alias_one, alias_two]
    assert repository.find_objects_by_name("andromeda galaxy") == [first, second]

    with pytest.raises(DuplicateRecordError):
        repository.create_object_alias(
            first.object_id, "ANDROMEDA GALAXY", "duplicate alias"
        )
    with pytest.raises(InvalidReferenceError):
        repository.create_object_alias(999, "unknown object alias", "catalog")
    with pytest.raises(InvalidReferenceError):
        repository.create_object_alias(
            first.object_id, "bad source alias", "catalog", source_id=999
        )

    updated = repository.update_object_alias(
        alias_one.alias_id,
        object_id=first.object_id,
        alias="Messier 31",
        alias_type="catalog name",
    )
    assert updated.alias == "Messier 31"
    repository.delete_object_alias(alias_two.alias_id)
    with pytest.raises(RecordNotFoundError):
        repository.get_object_alias(alias_two.alias_id)


def test_relationship_and_measurement_crud_preserve_scientific_values(repository):
    source = _source(repository)
    first = repository.create_object("M31", "galaxy")
    second = repository.create_object("M32", "galaxy")
    relation = repository.create_object_relationship(
        first.object_id,
        second.object_id,
        "satellite_of",
        source.source_id,
        description="Reported satellite relationship",
        confidence_or_status="candidate",
    )
    assert repository.get_object_relationship(relation.relationship_id) == relation
    assert repository.list_object_relationships() == [relation]

    measurement = repository.create_object_measurement(
        first.object_id,
        "distance",
        "780000.000",
        "pc",
        source.source_id,
        uncertainty="20000.00",
        uncertainty_plus="25000.00",
        uncertainty_minus="18000.00",
        measurement_method="example method",
        band="V",
        epoch="J2000",
        source_page="14",
        source_chapter="3",
        source_section="3.2",
    )
    assert repository.get_object_measurement(measurement.measurement_id) == (
        measurement
    )
    assert repository.list_object_measurements() == [measurement]
    assert measurement.value == "780000.000"
    assert measurement.uncertainty == "20000.00"
    assert measurement.uncertainty_plus == "25000.00"
    assert measurement.uncertainty_minus == "18000.00"
    assert measurement.band == "V"
    assert measurement.epoch == "J2000"
    assert repository.get_object_measurements(first.object_id) == [measurement]

    updated_measurement = repository.update_object_measurement(
        measurement.measurement_id,
        object_id=first.object_id,
        property_name="distance",
        value="781000.0000",
        unit="pc",
        source_id=source.source_id,
        uncertainty="0.0000",
        uncertainty_plus="0.0001",
        uncertainty_minus="0.0002",
        band="K",
        epoch="J2001",
    )
    assert updated_measurement.value == "781000.0000"
    assert updated_measurement.uncertainty == "0.0000"
    assert updated_measurement.uncertainty_plus == "0.0001"
    assert updated_measurement.uncertainty_minus == "0.0002"
    assert updated_measurement.band == "K"
    assert updated_measurement.epoch == "J2001"
    with pytest.raises(TypeError, match="decimal string"):
        repository.create_object_measurement(
            first.object_id,
            "distance",
            780000.0,
            "pc",
            source.source_id,
        )
    with pytest.raises(ValueError, match="non-negative"):
        repository.update_object_measurement(
            measurement.measurement_id,
            object_id=first.object_id,
            property_name="distance",
            value="1",
            unit="pc",
            source_id=source.source_id,
            uncertainty="-1",
        )
    with pytest.raises(InvalidReferenceError):
        repository.create_object_measurement(
            999, "distance", "1", "pc", source.source_id
        )
    with pytest.raises(ConstraintViolationError):
        repository.create_object_relationship(
            first.object_id, first.object_id, "self", source.source_id
        )

    repository.update_object_relationship(
        relation.relationship_id,
        source_object_id=second.object_id,
        target_object_id=first.object_id,
        relationship_type="associated_with",
        source_id=source.source_id,
    )
    repository.delete_object_relationship(relation.relationship_id)
    repository.delete_object_measurement(measurement.measurement_id)
    assert repository.list_object_relationships() == []
    assert repository.list_object_measurements() == []


def test_object_source_and_concept_source_associations_crud(repository):
    source = _source(repository)
    replacement_source = _source(repository, "replacement source")
    obj = repository.create_object("M42", "nebula")
    concept = _concept(repository, source_id=source.source_id)
    object_source = repository.create_object_source(
        obj.object_id,
        source.source_id,
        page="2",
        chapter="1",
        section="1.3",
    )
    assert repository.get_object_source(object_source.object_source_id) == (
        object_source
    )
    assert repository.list_object_sources() == [object_source]
    updated_object_source = repository.update_object_source(
        object_source.object_source_id,
        object_id=obj.object_id,
        source_id=replacement_source.source_id,
        source_role="catalog",
    )
    assert updated_object_source.source_id == replacement_source.source_id

    concept_source = repository.create_concept_source(
        concept.concept_id,
        source.source_id,
        page="10",
        section="2.1",
    )
    assert repository.get_concept_source(concept_source.concept_source_id) == (
        concept_source
    )
    assert repository.list_concept_sources() == [concept_source]
    updated_concept_source = repository.update_concept_source(
        concept_source.concept_source_id,
        concept_id=concept.concept_id,
        source_id=replacement_source.source_id,
        source_role="definition",
    )
    assert updated_concept_source.source_role == "definition"

    with pytest.raises(DuplicateRecordError):
        repository.create_object_source(
            obj.object_id,
            replacement_source.source_id,
            source_role="catalog",
        )
    with pytest.raises(DuplicateRecordError):
        repository.create_concept_source(
            concept.concept_id,
            replacement_source.source_id,
            source_role="definition",
        )
    with pytest.raises(InvalidReferenceError):
        repository.create_concept_source(concept.concept_id, 999)

    repository.delete_object_source(object_source.object_source_id)
    repository.delete_concept_source(concept_source.concept_source_id)
    assert repository.list_object_sources() == []
    assert repository.list_concept_sources() == []


def test_object_equation_concept_and_concept_relationship_crud(repository):
    source = _source(repository)
    first_concept = _concept(repository, "first concept", source.source_id)
    second_concept = _concept(repository, "second concept", source.source_id)
    equation = _equation(repository, first_concept.concept_id, source.source_id)
    obj = repository.create_object("Sun", "star")

    object_concept = repository.create_object_concept(
        obj.object_id,
        first_concept.concept_id,
        relationship_type="exemplifies",
        source_id=source.source_id,
    )
    object_equation = repository.create_object_equation(
        obj.object_id,
        equation.equation_id,
        relationship_type="applies_to",
        source_id=source.source_id,
    )
    concept_relation = repository.create_concept_relationship(
        first_concept.concept_id,
        second_concept.concept_id,
        "related_to",
        source.source_id,
        description="Sourced relation",
    )
    assert repository.get_object_concept(object_concept.object_concept_id) == (
        object_concept
    )
    assert repository.list_object_concepts() == [object_concept]
    assert repository.get_object_equation(object_equation.object_equation_id) == (
        object_equation
    )
    assert repository.list_object_equations() == [object_equation]
    assert repository.get_concept_relationship(
        concept_relation.concept_relationship_id
    ) == concept_relation
    assert repository.list_concept_relationships() == [concept_relation]

    updated_object_concept = repository.update_object_concept(
        object_concept.object_concept_id,
        object_id=obj.object_id,
        concept_id=first_concept.concept_id,
        relationship_type="describes",
    )
    updated_object_equation = repository.update_object_equation(
        object_equation.object_equation_id,
        object_id=obj.object_id,
        equation_id=equation.equation_id,
        relationship_type="illustrates",
    )
    updated_concept_relation = repository.update_concept_relationship(
        concept_relation.concept_relationship_id,
        concept_id=second_concept.concept_id,
        related_concept_id=first_concept.concept_id,
        relationship_type="contains",
        source_id=source.source_id,
    )
    assert updated_object_concept.relationship_type == "describes"
    assert updated_object_equation.relationship_type == "illustrates"
    assert updated_concept_relation.concept_id == second_concept.concept_id

    with pytest.raises(InvalidReferenceError):
        repository.create_object_equation(obj.object_id, 999)
    with pytest.raises(ConstraintViolationError):
        repository.create_concept_relationship(
            first_concept.concept_id,
            first_concept.concept_id,
            "self",
            source.source_id,
        )

    repository.delete_object_concept(object_concept.object_concept_id)
    repository.delete_object_equation(object_equation.object_equation_id)
    repository.delete_concept_relationship(
        concept_relation.concept_relationship_id
    )
    assert repository.list_object_concepts() == []
    assert repository.list_object_equations() == []
    assert repository.list_concept_relationships() == []


def test_object_references_use_restrict_deletion_and_transactions(repository):
    source = _source(repository)
    concept = _concept(repository, source_id=source.source_id)
    equation = _equation(repository, concept.concept_id, source.source_id)
    obj = repository.create_object("M1", "nebula")
    alias = repository.create_object_alias(obj.object_id, "Crab Nebula", "common")
    association = repository.create_object_equation(obj.object_id, equation.equation_id)

    with pytest.raises(InvalidReferenceError):
        repository.delete_object(obj.object_id)
    with pytest.raises(InvalidReferenceError):
        repository.delete_equation(equation.equation_id)
    with pytest.raises(InvalidReferenceError):
        repository.delete_source(source.source_id)

    with pytest.raises(RuntimeError, match="rollback object writes"):
        with repository.transaction():
            repository.delete_object_equation(association.object_equation_id)
            repository.delete_object_alias(alias.alias_id)
            raise RuntimeError("rollback object writes")
    assert repository.get_object_equation(association.object_equation_id) == (
        association
    )
    assert repository.get_object_alias(alias.alias_id) == alias

    repository.delete_object_equation(association.object_equation_id)
    repository.delete_object_alias(alias.alias_id)
    repository.delete_object(obj.object_id)

