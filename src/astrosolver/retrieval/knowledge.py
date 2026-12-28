"""Deterministic, source-preserving retrieval over the local SQLite store."""

from dataclasses import dataclass
import sqlite3
from typing import Any

from astrosolver.parser import ParsedQuestion, parse_question


@dataclass(frozen=True)
class SourceReference:
    source_id: int
    citation: str
    doi: str | None
    url: str | None
    role: str
    page: str | None = None
    chapter: str | None = None
    section: str | None = None


@dataclass(frozen=True)
class ObjectRecord:
    object_id: int
    primary_name: str
    object_type: str
    attributes: dict[str, Any]
    aliases: tuple[str, ...]
    measurements: tuple[dict[str, Any], ...]
    relationships: tuple[dict[str, Any], ...]
    sources: tuple[SourceReference, ...]


@dataclass(frozen=True)
class ConceptRecord:
    concept_id: int
    name: str
    description: str | None
    detailed_explanation: str | None
    verification_status: str
    synonyms: tuple[str, ...]
    sources: tuple[SourceReference, ...]


@dataclass(frozen=True)
class EquationRecord:
    equation_id: int
    name: str
    formula: str
    expression: str | None
    assumptions: str | None
    validity_conditions: str | None
    verification_status: str
    variables: tuple[dict[str, Any], ...]
    sources: tuple[SourceReference, ...]


@dataclass(frozen=True)
class KnowledgeResult:
    parsed_question: ParsedQuestion
    objects: tuple[ObjectRecord, ...]
    concepts: tuple[ConceptRecord, ...]
    equations: tuple[EquationRecord, ...]


class KnowledgeRetriever:
    """Retrieve local database records selected by the deterministic parser."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def retrieve(self, question: str) -> KnowledgeResult:
        parsed = parse_question(self._connection, question)
        return KnowledgeResult(
            parsed_question=parsed,
            objects=tuple(
                self._get_object(match.object_id)
                for match in parsed.object_matches
            ),
            concepts=tuple(
                self._get_concept(match.concept_id)
                for match in parsed.concept_matches
            ),
            equations=tuple(
                self._get_equation(match.equation_id)
                for match in parsed.equation_matches
            ),
        )

    def _get_object(self, object_id: int) -> ObjectRecord:
        row = self._fetch_one(
            "SELECT * FROM astronomical_objects WHERE object_id = ?",
            (object_id,),
            "astronomical object",
        )
        attributes = row
        aliases = self._connection.execute(
            """
            SELECT alias, source_id
            FROM object_aliases
            WHERE object_id = ?
            ORDER BY alias
            """,
            (object_id,),
        ).fetchall()
        measurements = self._fetch_all_dicts(
            """
            SELECT object_measurements.property_name,
                   object_measurements.value, object_measurements.unit,
                   object_measurements.uncertainty,
                   object_measurements.uncertainty_plus,
                   object_measurements.uncertainty_minus,
                   object_measurements.measurement_method,
                   object_measurements.observation_date,
                   object_measurements.band, object_measurements.epoch,
                   sources.citation AS source_citation,
                   object_measurements.source_page,
                   object_measurements.source_chapter,
                   object_measurements.source_section,
                   object_measurements.notes,
                   object_measurements.verification_status
            FROM object_measurements
            JOIN sources
              ON sources.source_id = object_measurements.source_id
            WHERE object_measurements.object_id = ?
            ORDER BY object_measurements.property_name,
                     object_measurements.measurement_id
            """,
            (object_id,),
        )
        relationships = self._fetch_all_dicts(
            """
            SELECT relationships.relationship_type, relationships.description,
                   relationships.confidence_or_status,
                   related.primary_name AS related_object,
                   sources.citation, sources.url, sources.doi
            FROM object_relationships AS relationships
            JOIN astronomical_objects AS related
              ON related.object_id = CASE
                    WHEN relationships.source_object_id = ?
                    THEN relationships.target_object_id
                    ELSE relationships.source_object_id
                 END
            JOIN sources ON sources.source_id = relationships.source_id
            WHERE relationships.source_object_id = ?
               OR relationships.target_object_id = ?
            ORDER BY relationships.relationship_type, related.primary_name
            """,
            (object_id, object_id, object_id),
        )
        sources = self._source_references(
            "object_sources",
            "object_id",
            object_id,
            attributes.get("source_id"),
            (
                attributes.get("primary_source_page"),
                attributes.get("primary_source_chapter"),
                attributes.get("primary_source_section"),
            ),
        )
        sources.extend(
            self._source_reference(
                source_id,
                "alias",
            )
            for _, source_id in aliases
            if source_id is not None
        )
        sources.extend(
            self._source_reference(
                row["source_id"],
                "measurement",
                row["source_page"],
                row["source_chapter"],
                row["source_section"],
            )
            for row in self._fetch_all_dicts(
                """
                SELECT source_id, source_page, source_chapter, source_section
                FROM object_measurements
                WHERE object_id = ?
                ORDER BY measurement_id
                """,
                (object_id,),
            )
        )
        return ObjectRecord(
            object_id=object_id,
            primary_name=attributes["primary_name"],
            object_type=attributes["object_type"],
            attributes=attributes,
            aliases=tuple(row[0] for row in aliases),
            measurements=tuple(measurements),
            relationships=tuple(relationships),
            sources=_deduplicate_sources(sources),
        )

    def _get_concept(self, concept_id: int) -> ConceptRecord:
        row = self._fetch_one(
            "SELECT * FROM concepts WHERE concept_id = ?",
            (concept_id,),
            "concept",
        )
        concept = row
        synonyms = self._connection.execute(
            """
            SELECT term, source_id
            FROM synonyms
            WHERE concept_id = ?
            ORDER BY term
            """,
            (concept_id,),
        ).fetchall()
        sources = self._source_references(
            "concept_sources",
            "concept_id",
            concept_id,
            concept["source_id"],
        )
        sources.extend(
            self._source_reference(source_id, "synonym")
            for _, source_id in synonyms
            if source_id is not None
        )
        return ConceptRecord(
            concept_id=concept_id,
            name=concept["name"],
            description=concept["description"],
            detailed_explanation=concept["detailed_explanation"],
            verification_status=concept["verification_status"],
            synonyms=tuple(row[0] for row in synonyms),
            sources=_deduplicate_sources(sources),
        )

    def _get_equation(self, equation_id: int) -> EquationRecord:
        row = self._fetch_one(
            "SELECT * FROM equations WHERE equation_id = ?",
            (equation_id,),
            "equation",
        )
        equation = row
        variables = self._fetch_all_dicts(
            """
            SELECT variables.variable_id, variables.symbol, variables.name,
                   variables.description, variables.unit,
                   variables.physical_dimension, variables.role,
                   variables.can_be_unknown, constants.name AS constant_name,
                   constants.value AS constant_value,
                   constants.unit AS constant_unit,
                   constants.uncertainty AS constant_uncertainty
            FROM variables
            LEFT JOIN constants ON constants.constant_id = variables.constant_id
            WHERE variables.equation_id = ?
            ORDER BY variables.variable_id
            """,
            (equation_id,),
        )
        sources = self._source_references(
            "equation_sources",
            "equation_id",
            equation_id,
            equation["primary_source_id"],
            (
                equation["primary_source_page"],
                equation["primary_source_chapter"],
                equation["primary_source_section"],
            ),
        )
        constant_ids = self._connection.execute(
            """
            SELECT DISTINCT constant_id
            FROM variables
            WHERE equation_id = ? AND constant_id IS NOT NULL
            ORDER BY constant_id
            """,
            (equation_id,),
        ).fetchall()
        for (constant_id,) in constant_ids:
            constant = self._fetch_one(
                """
                SELECT primary_source_id, primary_source_page,
                       primary_source_chapter, primary_source_section
                FROM constants WHERE constant_id = ?
                """,
                (constant_id,),
                "constant",
            )
            sources.extend(
                self._source_references(
                    "constant_sources",
                    "constant_id",
                    constant_id,
                    constant["primary_source_id"],
                    (
                        constant["primary_source_page"],
                        constant["primary_source_chapter"],
                        constant["primary_source_section"],
                    ),
                    primary_role="constant primary",
                    role_prefix="constant ",
                )
            )
        return EquationRecord(
            equation_id=equation_id,
            name=equation["name"],
            formula=equation["formula"],
            expression=equation["expression"],
            assumptions=equation["assumptions"],
            validity_conditions=equation["validity_conditions"],
            verification_status=equation["verification_status"],
            variables=tuple(variables),
            sources=_deduplicate_sources(sources),
        )

    def _source_references(
        self,
        association_table: str,
        foreign_key: str,
        record_id: int,
        primary_source_id: int | None,
        primary_locator: tuple[str | None, str | None, str | None] = (
            None,
            None,
            None,
        ),
        *,
        primary_role: str = "primary",
        role_prefix: str = "",
    ) -> list[SourceReference]:
        references: list[SourceReference] = []
        if primary_source_id is not None:
            references.append(
                self._source_reference(
                    primary_source_id,
                    primary_role,
                    *primary_locator,
                )
            )
        rows = self._connection.execute(
            f"""
            SELECT association.source_id, association.source_role,
                   association.page, association.chapter, association.section
            FROM {association_table} AS association
            WHERE association.{foreign_key} = ?
            ORDER BY association.source_id, association.source_role,
                     association.page, association.chapter, association.section
            """,
            (record_id,),
        ).fetchall()
        references.extend(
            self._source_reference(
                source_id,
                f"{role_prefix}{role}",
                page,
                chapter,
                section,
            )
            for source_id, role, page, chapter, section in rows
        )
        return references

    def _source_reference(
        self,
        source_id: int,
        role: str,
        page: str | None = None,
        chapter: str | None = None,
        section: str | None = None,
    ) -> SourceReference:
        row = self._fetch_one(
            "SELECT citation, doi, url FROM sources WHERE source_id = ?",
            (source_id,),
            "source",
        )
        return SourceReference(
            source_id=source_id,
            citation=row["citation"],
            doi=row["doi"],
            url=row["url"],
            role=role,
            page=page,
            chapter=chapter,
            section=section,
        )

    def _fetch_one(
        self,
        sql: str,
        parameters: tuple[Any, ...],
        record_name: str,
    ) -> dict[str, Any]:
        cursor = self._connection.execute(sql, parameters)
        row = cursor.fetchone()
        if row is None:
            raise LookupError(f"{record_name} was not found")
        names = tuple(column[0] for column in cursor.description or ())
        return dict(zip(names, row))

    def _fetch_all_dicts(
        self,
        sql: str,
        parameters: tuple[Any, ...],
    ) -> list[dict[str, Any]]:
        cursor = self._connection.execute(sql, parameters)
        names = tuple(column[0] for column in cursor.description or ())
        return [
            dict(zip(names, row))
            for row in cursor.fetchall()
        ]


def _deduplicate_sources(
    references: list[SourceReference],
) -> tuple[SourceReference, ...]:
    unique: dict[
        tuple[int, str, str | None, str | None, str | None],
        SourceReference,
    ] = {}
    for reference in references:
        key = (
            reference.source_id,
            reference.role,
            reference.page,
            reference.chapter,
            reference.section,
        )
        unique[key] = reference
    return tuple(unique.values())
