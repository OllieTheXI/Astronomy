"""Deterministic, source-preserving retrieval over the local SQLite store."""

from dataclasses import dataclass, replace
from pathlib import Path
import sqlite3
from typing import Any

from astrosolver.curation import ApprovedClaim, CurationJournal
from astrosolver.parser import ParsedQuestion, parse_question
from astrosolver.retrieval.reasoning import (
    DerivedInference,
    SourcedGraphEdge,
    reason_over_graph,
)
from astrosolver.ranking import DEFAULT_RANKING_CONFIG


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
class ConceptRelationshipReference:
    related_concept_name: str
    relationship_type: str
    description: str | None
    direction: str
    source: SourceReference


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
    concept_associations: tuple["ObjectConceptAssociation", ...] = ()


@dataclass(frozen=True)
class ConceptRecord:
    concept_id: int
    name: str
    description: str | None
    detailed_explanation: str | None
    verification_status: str
    synonyms: tuple[str, ...]
    sources: tuple[SourceReference, ...]
    relationships: tuple[ConceptRelationshipReference, ...] = ()


@dataclass(frozen=True)
class ObjectConceptAssociation:
    relationship_type: str
    concept: ConceptRecord
    source: SourceReference | None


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
    description: str | None = None


@dataclass(frozen=True)
class KnowledgeResult:
    parsed_question: ParsedQuestion
    objects: tuple[ObjectRecord, ...]
    concepts: tuple[ConceptRecord, ...]
    equations: tuple[EquationRecord, ...]
    related_edges: tuple[SourcedGraphEdge, ...] = ()
    derived_inferences: tuple[DerivedInference, ...] = ()
    reported_disagreements: tuple[SourcedGraphEdge, ...] = ()
    curated_claims: tuple[ApprovedClaim, ...] = ()


class KnowledgeRetriever:
    """Retrieve local database records selected by the deterministic parser."""

    def __init__(
        self,
        connection: sqlite3.Connection,
        journal_path: str | Path | None = None,
    ) -> None:
        self._connection = connection
        self._journal = (
            CurationJournal(journal_path) if journal_path is not None else None
        )

    def retrieve(self, question: str) -> KnowledgeResult:
        parsed = parse_question(self._connection, question)
        if self._journal is not None:
            parsed = self._apply_feedback(parsed)
        objects = tuple(
            self._get_object(match.object_id)
            for match in parsed.object_matches
        )
        concepts = tuple(
            self._get_concept(match.concept_id)
            for match in parsed.concept_matches
        )
        equations = tuple(
            self._get_equation(match.equation_id)
            for match in parsed.equation_matches
        )
        concept_ids = {concept.concept_id for concept in concepts}
        concept_ids.update(
            association.concept.concept_id
            for obj in objects
            for association in obj.concept_associations
        )
        if equations:
            placeholders = ",".join("?" for _ in equations)
            concept_ids.update(
                row[0]
                for row in self._connection.execute(
                    "SELECT concept_id FROM equations "
                    f"WHERE equation_id IN ({placeholders})",
                    tuple(equation.equation_id for equation in equations),
                )
            )
        reasoning = reason_over_graph(self._connection, concept_ids)
        curated_claims = (
            self._journal.approved_claims(
                {
                    concept.name
                    for concept in concepts
                }
                | {
                    association.concept.name
                    for obj in objects
                    for association in obj.concept_associations
                },
                question,
            )
            if self._journal is not None
            else ()
        )
        return KnowledgeResult(
            parsed_question=parsed,
            objects=objects,
            concepts=concepts,
            equations=equations,
            related_edges=reasoning.related_edges,
            derived_inferences=reasoning.derived_inferences,
            reported_disagreements=reasoning.reported_disagreements,
            curated_claims=curated_claims,
        )

    def _apply_feedback(self, parsed: ParsedQuestion) -> ParsedQuestion:
        if self._journal is None:
            return parsed
        question = parsed.original_text

        def rank_matches(matches: tuple[Any, ...], entity_type: str) -> tuple[Any, ...]:
            ranked = tuple(
                replace(
                    match,
                    score=match.score
                    + self._journal.feedback_adjustment(
                        question,
                        entity_type,
                        (
                            match.primary_name
                            if entity_type == "object"
                            else match.name
                        ),
                    )
                    * DEFAULT_RANKING_CONFIG.feedback_weight,
                )
                for match in matches
            )
            id_attribute = {
                "object": "object_id",
                "concept": "concept_id",
                "equation": "equation_id",
            }[entity_type]
            return tuple(
                sorted(
                    ranked,
                    key=lambda match: (
                        -match.score,
                        getattr(match, id_attribute),
                    ),
                )
            )

        objects = rank_matches(parsed.object_matches, "object")
        concepts = rank_matches(parsed.concept_matches, "concept")
        equations = rank_matches(parsed.equation_matches, "equation")
        fact_intent = replace(
            parsed.fact_lookup_intent,
            object_names=[match.primary_name for match in objects],
        )
        return replace(
            parsed,
            object_matches=objects,
            concept_matches=concepts,
            equation_matches=equations,
            fact_lookup_intent=fact_intent,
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
        concept_associations = []
        for concept_id, relationship_type, source_id in self._connection.execute(
            """
            SELECT concept_id, relationship_type, source_id
            FROM object_concepts
            WHERE object_id = ?
            ORDER BY concept_id, relationship_type
            """,
            (object_id,),
        ):
            concept_associations.append(
                ObjectConceptAssociation(
                    relationship_type=relationship_type,
                    concept=self._get_concept(concept_id),
                    source=(
                        self._source_reference(
                            source_id,
                            "object concept association",
                        )
                        if source_id is not None
                        else None
                    ),
                )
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
            concept_associations=tuple(concept_associations),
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
        relationship_rows = self._connection.execute(
            """
            SELECT related.name, relationships.relationship_type,
                   relationships.description, relationships.concept_id,
                   sources.source_id, sources.citation, sources.doi, sources.url
            FROM concept_relationships AS relationships
            JOIN concepts AS related
              ON related.concept_id = CASE
                    WHEN relationships.concept_id = ?
                    THEN relationships.related_concept_id
                    ELSE relationships.concept_id
                 END
            JOIN sources ON sources.source_id = relationships.source_id
            WHERE relationships.concept_id = ?
               OR relationships.related_concept_id = ?
            ORDER BY relationships.relationship_type, related.name
            """,
            (concept_id, concept_id, concept_id),
        ).fetchall()
        relationships = tuple(
            ConceptRelationshipReference(
                related_concept_name=name,
                relationship_type=relationship_type,
                description=description,
                direction=(
                    "outgoing"
                    if relationship_concept_id == concept_id
                    else "incoming"
                ),
                source=SourceReference(
                    source_id=source_id,
                    citation=citation,
                    doi=doi,
                    url=url,
                    role="concept relationship",
                ),
            )
            for (
                name,
                relationship_type,
                description,
                relationship_concept_id,
                source_id,
                citation,
                doi,
                url,
            ) in relationship_rows
        )
        return ConceptRecord(
            concept_id=concept_id,
            name=concept["name"],
            description=concept["description"],
            detailed_explanation=concept["detailed_explanation"],
            verification_status=concept["verification_status"],
            synonyms=tuple(row[0] for row in synonyms),
            sources=_deduplicate_sources(sources),
            relationships=relationships,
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
            description=equation["description"],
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
