"""CRUD and lookup operations for astronomical objects and their links."""

from dataclasses import dataclass
from decimal import Decimal

from astrosolver.db.repository import (
    RecordNotFoundError,
    Repository,
    _materialize,
    _validate_decimal_text,
)


@dataclass(frozen=True)
class AstronomicalObject:
    object_id: int
    primary_name: str
    object_type: str
    subtype: str | None
    constellation: str | None
    ra: str | None
    dec: str | None
    coordinate_frame: str
    coordinate_epoch: str | None
    distance_value: str | None
    distance_unit: str | None
    distance_uncertainty: str | None
    apparent_magnitude: str | None
    absolute_magnitude: str | None
    redshift: str | None
    angular_size: str | None
    angular_size_unit: str | None
    physical_size: str | None
    physical_size_unit: str | None
    morphological_class: str | None
    description: str | None
    verification_status: str
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class ObjectAlias:
    alias_id: int
    object_id: int
    alias: str
    alias_type: str
    source_id: int | None


@dataclass(frozen=True)
class ObjectRelationship:
    relationship_id: int
    source_object_id: int
    target_object_id: int
    relationship_type: str
    description: str | None
    source_id: int
    confidence_or_status: str


@dataclass(frozen=True)
class ObjectMeasurement:
    measurement_id: int
    object_id: int
    property_name: str
    value: str
    unit: str
    uncertainty: str | None
    measurement_method: str | None
    observation_date: str | None
    source_id: int
    source_page: str | None
    source_chapter: str | None
    source_section: str | None
    notes: str | None
    verification_status: str
    uncertainty_plus: str | None = None
    uncertainty_minus: str | None = None
    band: str | None = None
    epoch: str | None = None


@dataclass(frozen=True)
class ObjectSource:
    object_source_id: int
    object_id: int
    source_id: int
    source_role: str
    page: str | None
    chapter: str | None
    section: str | None


@dataclass(frozen=True)
class ObjectConceptAssociation:
    object_concept_id: int
    object_id: int
    concept_id: int
    relationship_type: str
    source_id: int | None


@dataclass(frozen=True)
class ObjectEquationAssociation:
    object_equation_id: int
    object_id: int
    equation_id: int
    relationship_type: str
    source_id: int | None


@dataclass(frozen=True)
class ConceptSource:
    concept_source_id: int
    concept_id: int
    source_id: int
    source_role: str
    page: str | None
    chapter: str | None
    section: str | None


@dataclass(frozen=True)
class ConceptRelationship:
    concept_relationship_id: int
    concept_id: int
    related_concept_id: int
    relationship_type: str
    source_id: int
    description: str | None


class ObjectRepository(Repository):
    """Repository for object records, measurements, aliases, and links."""

    def create_object(
        self,
        primary_name: str,
        object_type: str,
        *,
        subtype: str | None = None,
        constellation: str | None = None,
        ra: str | None = None,
        dec: str | None = None,
        coordinate_frame: str = "ICRS",
        coordinate_epoch: str | None = None,
        distance_value: str | None = None,
        distance_unit: str | None = None,
        distance_uncertainty: str | None = None,
        apparent_magnitude: str | None = None,
        absolute_magnitude: str | None = None,
        redshift: str | None = None,
        angular_size: str | None = None,
        angular_size_unit: str | None = None,
        physical_size: str | None = None,
        physical_size_unit: str | None = None,
        morphological_class: str | None = None,
        description: str | None = None,
        verification_status: str = "unverified",
    ) -> AstronomicalObject:
        _validate_object_values(
            ra=ra,
            dec=dec,
            distance_value=distance_value,
            distance_uncertainty=distance_uncertainty,
            apparent_magnitude=apparent_magnitude,
            absolute_magnitude=absolute_magnitude,
            redshift=redshift,
            angular_size=angular_size,
            physical_size=physical_size,
        )
        return self._insert(
            "astronomical_objects",
            "object_id",
            (
                "primary_name",
                "object_type",
                "subtype",
                "constellation",
                "ra",
                "dec",
                "coordinate_frame",
                "coordinate_epoch",
                "distance_value",
                "distance_unit",
                "distance_uncertainty",
                "apparent_magnitude",
                "absolute_magnitude",
                "redshift",
                "angular_size",
                "angular_size_unit",
                "physical_size",
                "physical_size_unit",
                "morphological_class",
                "description",
                "verification_status",
            ),
            (
                primary_name,
                object_type,
                subtype,
                constellation,
                ra,
                dec,
                coordinate_frame,
                coordinate_epoch,
                distance_value,
                distance_unit,
                distance_uncertainty,
                apparent_magnitude,
                absolute_magnitude,
                redshift,
                angular_size,
                angular_size_unit,
                physical_size,
                physical_size_unit,
                morphological_class,
                description,
                verification_status,
            ),
            AstronomicalObject,
            "astronomical object",
        )

    def get_object(self, object_id: int) -> AstronomicalObject:
        return self._get(
            "astronomical_objects",
            "object_id",
            object_id,
            AstronomicalObject,
            "astronomical object",
        )

    def list_objects(self) -> list[AstronomicalObject]:
        return self._list("astronomical_objects", "object_id", AstronomicalObject)

    def find_objects_by_name(self, name: str) -> list[AstronomicalObject]:
        """Return all exact primary-name or alias matches; never pick a tie."""
        cursor = self._connection.execute(
            """
            SELECT DISTINCT objects.*
            FROM astronomical_objects AS objects
            LEFT JOIN object_aliases AS aliases
                ON aliases.object_id = objects.object_id
            WHERE objects.primary_name = ? COLLATE NOCASE
               OR aliases.alias = ? COLLATE NOCASE
            ORDER BY objects.object_id
            """,
            (name, name),
        )
        return [
            _materialize(cursor, row, AstronomicalObject)
            for row in cursor.fetchall()
        ]

    def update_object(
        self,
        object_id: int,
        *,
        primary_name: str,
        object_type: str,
        subtype: str | None = None,
        constellation: str | None = None,
        ra: str | None = None,
        dec: str | None = None,
        coordinate_frame: str = "ICRS",
        coordinate_epoch: str | None = None,
        distance_value: str | None = None,
        distance_unit: str | None = None,
        distance_uncertainty: str | None = None,
        apparent_magnitude: str | None = None,
        absolute_magnitude: str | None = None,
        redshift: str | None = None,
        angular_size: str | None = None,
        angular_size_unit: str | None = None,
        physical_size: str | None = None,
        physical_size_unit: str | None = None,
        morphological_class: str | None = None,
        description: str | None = None,
        verification_status: str = "unverified",
    ) -> AstronomicalObject:
        _validate_object_values(
            ra=ra,
            dec=dec,
            distance_value=distance_value,
            distance_uncertainty=distance_uncertainty,
            apparent_magnitude=apparent_magnitude,
            absolute_magnitude=absolute_magnitude,
            redshift=redshift,
            angular_size=angular_size,
            physical_size=physical_size,
        )
        columns = (
            "primary_name",
            "object_type",
            "subtype",
            "constellation",
            "ra",
            "dec",
            "coordinate_frame",
            "coordinate_epoch",
            "distance_value",
            "distance_unit",
            "distance_uncertainty",
            "apparent_magnitude",
            "absolute_magnitude",
            "redshift",
            "angular_size",
            "angular_size_unit",
            "physical_size",
            "physical_size_unit",
            "morphological_class",
            "description",
            "verification_status",
        )
        values = (
            primary_name,
            object_type,
            subtype,
            constellation,
            ra,
            dec,
            coordinate_frame,
            coordinate_epoch,
            distance_value,
            distance_unit,
            distance_uncertainty,
            apparent_magnitude,
            absolute_magnitude,
            redshift,
            angular_size,
            angular_size_unit,
            physical_size,
            physical_size_unit,
            morphological_class,
            description,
            verification_status,
        )
        assignments = ", ".join(f"{column} = ?" for column in columns)
        cursor = self._write(
            f"UPDATE astronomical_objects SET {assignments}, "
            "updated_at = CURRENT_TIMESTAMP WHERE object_id = ?",
            (*values, object_id),
            "astronomical object",
            "update",
        )
        if cursor.rowcount == 0:
            raise RecordNotFoundError(
                f"astronomical object {object_id} was not found"
            )
        return self.get_object(object_id)

    def delete_object(self, object_id: int) -> None:
        self._delete(
            "astronomical_objects", "object_id", object_id, "astronomical object"
        )

    def create_object_alias(
        self,
        object_id: int,
        alias: str,
        alias_type: str,
        *,
        source_id: int | None = None,
    ) -> ObjectAlias:
        return self._insert(
            "object_aliases",
            "alias_id",
            ("object_id", "alias", "alias_type", "source_id"),
            (object_id, alias, alias_type, source_id),
            ObjectAlias,
            "object alias",
        )

    def get_object_alias(self, alias_id: int) -> ObjectAlias:
        return self._get(
            "object_aliases", "alias_id", alias_id, ObjectAlias, "object alias"
        )

    def list_object_aliases(self) -> list[ObjectAlias]:
        return self._list("object_aliases", "alias_id", ObjectAlias)

    def update_object_alias(
        self,
        alias_id: int,
        *,
        object_id: int,
        alias: str,
        alias_type: str,
        source_id: int | None = None,
    ) -> ObjectAlias:
        return self._update(
            "object_aliases",
            "alias_id",
            alias_id,
            ("object_id", "alias", "alias_type", "source_id"),
            (object_id, alias, alias_type, source_id),
            ObjectAlias,
            "object alias",
        )

    def delete_object_alias(self, alias_id: int) -> None:
        self._delete("object_aliases", "alias_id", alias_id, "object alias")

    def create_object_relationship(
        self,
        source_object_id: int,
        target_object_id: int,
        relationship_type: str,
        source_id: int,
        *,
        description: str | None = None,
        confidence_or_status: str = "reported",
    ) -> ObjectRelationship:
        return self._insert(
            "object_relationships",
            "relationship_id",
            (
                "source_object_id",
                "target_object_id",
                "relationship_type",
                "description",
                "source_id",
                "confidence_or_status",
            ),
            (
                source_object_id,
                target_object_id,
                relationship_type,
                description,
                source_id,
                confidence_or_status,
            ),
            ObjectRelationship,
            "object relationship",
        )

    def get_object_relationship(
        self, relationship_id: int
    ) -> ObjectRelationship:
        return self._get(
            "object_relationships",
            "relationship_id",
            relationship_id,
            ObjectRelationship,
            "object relationship",
        )

    def list_object_relationships(self) -> list[ObjectRelationship]:
        return self._list(
            "object_relationships", "relationship_id", ObjectRelationship
        )

    def update_object_relationship(
        self,
        relationship_id: int,
        *,
        source_object_id: int,
        target_object_id: int,
        relationship_type: str,
        source_id: int,
        description: str | None = None,
        confidence_or_status: str = "reported",
    ) -> ObjectRelationship:
        return self._update(
            "object_relationships",
            "relationship_id",
            relationship_id,
            (
                "source_object_id",
                "target_object_id",
                "relationship_type",
                "description",
                "source_id",
                "confidence_or_status",
            ),
            (
                source_object_id,
                target_object_id,
                relationship_type,
                description,
                source_id,
                confidence_or_status,
            ),
            ObjectRelationship,
            "object relationship",
        )

    def delete_object_relationship(self, relationship_id: int) -> None:
        self._delete(
            "object_relationships",
            "relationship_id",
            relationship_id,
            "object relationship",
        )

    def create_object_measurement(
        self,
        object_id: int,
        property_name: str,
        value: str,
        unit: str,
        source_id: int,
        *,
        uncertainty: str | None = None,
        uncertainty_plus: str | None = None,
        uncertainty_minus: str | None = None,
        measurement_method: str | None = None,
        observation_date: str | None = None,
        band: str | None = None,
        epoch: str | None = None,
        source_page: str | None = None,
        source_chapter: str | None = None,
        source_section: str | None = None,
        notes: str | None = None,
        verification_status: str = "unverified",
    ) -> ObjectMeasurement:
        value = _validate_decimal_text(value, "measurement value")
        if uncertainty is not None:
            uncertainty = _validate_decimal_text(
                uncertainty, "measurement uncertainty", nonnegative=True
            )
        if uncertainty_plus is not None:
            uncertainty_plus = _validate_decimal_text(
                uncertainty_plus,
                "positive measurement uncertainty",
                nonnegative=True,
            )
        if uncertainty_minus is not None:
            uncertainty_minus = _validate_decimal_text(
                uncertainty_minus,
                "negative measurement uncertainty",
                nonnegative=True,
            )
        return self._insert(
            "object_measurements",
            "measurement_id",
            (
                "object_id",
                "property_name",
                "value",
                "unit",
                "uncertainty",
                "measurement_method",
                "observation_date",
                "source_id",
                "source_page",
                "source_chapter",
                "source_section",
                "notes",
                "verification_status",
                "uncertainty_plus",
                "uncertainty_minus",
                "band",
                "epoch",
            ),
            (
                object_id,
                property_name,
                value,
                unit,
                uncertainty,
                measurement_method,
                observation_date,
                source_id,
                source_page,
                source_chapter,
                source_section,
                notes,
                verification_status,
                uncertainty_plus,
                uncertainty_minus,
                band,
                epoch,
            ),
            ObjectMeasurement,
            "object measurement",
        )

    def get_object_measurement(self, measurement_id: int) -> ObjectMeasurement:
        return self._get(
            "object_measurements",
            "measurement_id",
            measurement_id,
            ObjectMeasurement,
            "object measurement",
        )

    def list_object_measurements(self) -> list[ObjectMeasurement]:
        return self._list(
            "object_measurements", "measurement_id", ObjectMeasurement
        )

    def get_object_measurements(
        self,
        object_id: int,
    ) -> list[ObjectMeasurement]:
        cursor = self._connection.execute(
            """
            SELECT * FROM object_measurements
            WHERE object_id = ?
            ORDER BY property_name, measurement_id
            """,
            (object_id,),
        )
        return [
            _materialize(cursor, row, ObjectMeasurement)
            for row in cursor.fetchall()
        ]

    def update_object_measurement(
        self,
        measurement_id: int,
        *,
        object_id: int,
        property_name: str,
        value: str,
        unit: str,
        source_id: int,
        uncertainty: str | None = None,
        uncertainty_plus: str | None = None,
        uncertainty_minus: str | None = None,
        measurement_method: str | None = None,
        observation_date: str | None = None,
        band: str | None = None,
        epoch: str | None = None,
        source_page: str | None = None,
        source_chapter: str | None = None,
        source_section: str | None = None,
        notes: str | None = None,
        verification_status: str = "unverified",
    ) -> ObjectMeasurement:
        value = _validate_decimal_text(value, "measurement value")
        if uncertainty is not None:
            uncertainty = _validate_decimal_text(
                uncertainty, "measurement uncertainty", nonnegative=True
            )
        if uncertainty_plus is not None:
            uncertainty_plus = _validate_decimal_text(
                uncertainty_plus,
                "positive measurement uncertainty",
                nonnegative=True,
            )
        if uncertainty_minus is not None:
            uncertainty_minus = _validate_decimal_text(
                uncertainty_minus,
                "negative measurement uncertainty",
                nonnegative=True,
            )
        return self._update(
            "object_measurements",
            "measurement_id",
            measurement_id,
            (
                "object_id",
                "property_name",
                "value",
                "unit",
                "uncertainty",
                "measurement_method",
                "observation_date",
                "source_id",
                "source_page",
                "source_chapter",
                "source_section",
                "notes",
                "verification_status",
                "uncertainty_plus",
                "uncertainty_minus",
                "band",
                "epoch",
            ),
            (
                object_id,
                property_name,
                value,
                unit,
                uncertainty,
                measurement_method,
                observation_date,
                source_id,
                source_page,
                source_chapter,
                source_section,
                notes,
                verification_status,
                uncertainty_plus,
                uncertainty_minus,
                band,
                epoch,
            ),
            ObjectMeasurement,
            "object measurement",
        )

    def delete_object_measurement(self, measurement_id: int) -> None:
        self._delete(
            "object_measurements",
            "measurement_id",
            measurement_id,
            "object measurement",
        )

    def create_object_source(
        self,
        object_id: int,
        source_id: int,
        *,
        source_role: str = "reference",
        page: str | None = None,
        chapter: str | None = None,
        section: str | None = None,
    ) -> ObjectSource:
        return self._insert(
            "object_sources",
            "object_source_id",
            ("object_id", "source_id", "source_role", "page", "chapter", "section"),
            (object_id, source_id, source_role, page, chapter, section),
            ObjectSource,
            "object source association",
        )

    def get_object_source(self, object_source_id: int) -> ObjectSource:
        return self._get(
            "object_sources",
            "object_source_id",
            object_source_id,
            ObjectSource,
            "object source association",
        )

    def list_object_sources(self) -> list[ObjectSource]:
        return self._list("object_sources", "object_source_id", ObjectSource)

    def update_object_source(
        self,
        object_source_id: int,
        *,
        object_id: int,
        source_id: int,
        source_role: str = "reference",
        page: str | None = None,
        chapter: str | None = None,
        section: str | None = None,
    ) -> ObjectSource:
        return self._update(
            "object_sources",
            "object_source_id",
            object_source_id,
            ("object_id", "source_id", "source_role", "page", "chapter", "section"),
            (object_id, source_id, source_role, page, chapter, section),
            ObjectSource,
            "object source association",
        )

    def delete_object_source(self, object_source_id: int) -> None:
        self._delete(
            "object_sources",
            "object_source_id",
            object_source_id,
            "object source association",
        )

    def create_object_concept(
        self,
        object_id: int,
        concept_id: int,
        *,
        relationship_type: str = "associated",
        source_id: int | None = None,
    ) -> ObjectConceptAssociation:
        return self._insert(
            "object_concepts",
            "object_concept_id",
            ("object_id", "concept_id", "relationship_type", "source_id"),
            (object_id, concept_id, relationship_type, source_id),
            ObjectConceptAssociation,
            "object-concept association",
        )

    def get_object_concept(
        self, object_concept_id: int
    ) -> ObjectConceptAssociation:
        return self._get(
            "object_concepts",
            "object_concept_id",
            object_concept_id,
            ObjectConceptAssociation,
            "object-concept association",
        )

    def list_object_concepts(self) -> list[ObjectConceptAssociation]:
        return self._list(
            "object_concepts", "object_concept_id", ObjectConceptAssociation
        )

    def update_object_concept(
        self,
        object_concept_id: int,
        *,
        object_id: int,
        concept_id: int,
        relationship_type: str = "associated",
        source_id: int | None = None,
    ) -> ObjectConceptAssociation:
        return self._update(
            "object_concepts",
            "object_concept_id",
            object_concept_id,
            ("object_id", "concept_id", "relationship_type", "source_id"),
            (object_id, concept_id, relationship_type, source_id),
            ObjectConceptAssociation,
            "object-concept association",
        )

    def delete_object_concept(self, object_concept_id: int) -> None:
        self._delete(
            "object_concepts",
            "object_concept_id",
            object_concept_id,
            "object-concept association",
        )

    def create_object_equation(
        self,
        object_id: int,
        equation_id: int,
        *,
        relationship_type: str = "relevant",
        source_id: int | None = None,
    ) -> ObjectEquationAssociation:
        return self._insert(
            "object_equations",
            "object_equation_id",
            ("object_id", "equation_id", "relationship_type", "source_id"),
            (object_id, equation_id, relationship_type, source_id),
            ObjectEquationAssociation,
            "object-equation association",
        )

    def get_object_equation(
        self, object_equation_id: int
    ) -> ObjectEquationAssociation:
        return self._get(
            "object_equations",
            "object_equation_id",
            object_equation_id,
            ObjectEquationAssociation,
            "object-equation association",
        )

    def list_object_equations(self) -> list[ObjectEquationAssociation]:
        return self._list(
            "object_equations", "object_equation_id", ObjectEquationAssociation
        )

    def update_object_equation(
        self,
        object_equation_id: int,
        *,
        object_id: int,
        equation_id: int,
        relationship_type: str = "relevant",
        source_id: int | None = None,
    ) -> ObjectEquationAssociation:
        return self._update(
            "object_equations",
            "object_equation_id",
            object_equation_id,
            ("object_id", "equation_id", "relationship_type", "source_id"),
            (object_id, equation_id, relationship_type, source_id),
            ObjectEquationAssociation,
            "object-equation association",
        )

    def delete_object_equation(self, object_equation_id: int) -> None:
        self._delete(
            "object_equations",
            "object_equation_id",
            object_equation_id,
            "object-equation association",
        )

    def create_concept_source(
        self,
        concept_id: int,
        source_id: int,
        *,
        source_role: str = "reference",
        page: str | None = None,
        chapter: str | None = None,
        section: str | None = None,
    ) -> ConceptSource:
        return self._insert(
            "concept_sources",
            "concept_source_id",
            ("concept_id", "source_id", "source_role", "page", "chapter", "section"),
            (concept_id, source_id, source_role, page, chapter, section),
            ConceptSource,
            "concept source association",
        )

    def get_concept_source(self, concept_source_id: int) -> ConceptSource:
        return self._get(
            "concept_sources",
            "concept_source_id",
            concept_source_id,
            ConceptSource,
            "concept source association",
        )

    def list_concept_sources(self) -> list[ConceptSource]:
        return self._list(
            "concept_sources", "concept_source_id", ConceptSource
        )

    def update_concept_source(
        self,
        concept_source_id: int,
        *,
        concept_id: int,
        source_id: int,
        source_role: str = "reference",
        page: str | None = None,
        chapter: str | None = None,
        section: str | None = None,
    ) -> ConceptSource:
        return self._update(
            "concept_sources",
            "concept_source_id",
            concept_source_id,
            ("concept_id", "source_id", "source_role", "page", "chapter", "section"),
            (concept_id, source_id, source_role, page, chapter, section),
            ConceptSource,
            "concept source association",
        )

    def delete_concept_source(self, concept_source_id: int) -> None:
        self._delete(
            "concept_sources",
            "concept_source_id",
            concept_source_id,
            "concept source association",
        )

    def create_concept_relationship(
        self,
        concept_id: int,
        related_concept_id: int,
        relationship_type: str,
        source_id: int,
        *,
        description: str | None = None,
    ) -> ConceptRelationship:
        return self._insert(
            "concept_relationships",
            "concept_relationship_id",
            (
                "concept_id",
                "related_concept_id",
                "relationship_type",
                "source_id",
                "description",
            ),
            (
                concept_id,
                related_concept_id,
                relationship_type,
                source_id,
                description,
            ),
            ConceptRelationship,
            "concept relationship",
        )

    def get_concept_relationship(
        self, concept_relationship_id: int
    ) -> ConceptRelationship:
        return self._get(
            "concept_relationships",
            "concept_relationship_id",
            concept_relationship_id,
            ConceptRelationship,
            "concept relationship",
        )

    def list_concept_relationships(self) -> list[ConceptRelationship]:
        return self._list(
            "concept_relationships",
            "concept_relationship_id",
            ConceptRelationship,
        )

    def update_concept_relationship(
        self,
        concept_relationship_id: int,
        *,
        concept_id: int,
        related_concept_id: int,
        relationship_type: str,
        source_id: int,
        description: str | None = None,
    ) -> ConceptRelationship:
        return self._update(
            "concept_relationships",
            "concept_relationship_id",
            concept_relationship_id,
            (
                "concept_id",
                "related_concept_id",
                "relationship_type",
                "source_id",
                "description",
            ),
            (
                concept_id,
                related_concept_id,
                relationship_type,
                source_id,
                description,
            ),
            ConceptRelationship,
            "concept relationship",
        )

    def delete_concept_relationship(
        self, concept_relationship_id: int
    ) -> None:
        self._delete(
            "concept_relationships",
            "concept_relationship_id",
            concept_relationship_id,
            "concept relationship",
        )

def _validate_object_values(
    *,
    ra: str | None,
    dec: str | None,
    distance_value: str | None,
    distance_uncertainty: str | None,
    apparent_magnitude: str | None,
    absolute_magnitude: str | None,
    redshift: str | None,
    angular_size: str | None,
    physical_size: str | None,
) -> None:
    if ra is not None:
        _validate_coordinate(ra, "ra", Decimal("0"), Decimal("360"), upper_open=True)
    if dec is not None:
        _validate_coordinate(dec, "dec", Decimal("-90"), Decimal("90"))

    for field_name, value in (
        ("distance_value", distance_value),
        ("apparent_magnitude", apparent_magnitude),
        ("absolute_magnitude", absolute_magnitude),
        ("redshift", redshift),
        ("angular_size", angular_size),
        ("physical_size", physical_size),
    ):
        if value is not None:
            _validate_decimal_text(value, field_name)
    if distance_uncertainty is not None:
        _validate_decimal_text(
            distance_uncertainty, "distance_uncertainty", nonnegative=True
        )


def _validate_coordinate(
    value: str,
    field_name: str,
    lower: Decimal,
    upper: Decimal,
    *,
    upper_open: bool = False,
) -> None:
    _validate_decimal_text(value, field_name)
    coordinate = Decimal(value)
    if coordinate < lower or coordinate > upper:
        raise ValueError(f"{field_name} is outside its valid degree range")
    if upper_open and coordinate == upper:
        raise ValueError(f"{field_name} must be less than {upper}")
