"""Offline question workflow without automatic value or equation guessing."""

from dataclasses import dataclass, replace
from collections.abc import Mapping, Sequence
from difflib import SequenceMatcher
import re
import sqlite3
from pathlib import Path
from typing import Any

from astrosolver.curation import (
    CurationJournal,
    journal_path_for_connection,
    synchronize_curation_actions,
)
from astrosolver.math_engine.calculator import CalculationResult, calculate
from astrosolver.math_engine.expression_parser import load_equation_definition
from astrosolver.math_engine.unit_engine import convert as convert_unit
from astrosolver.db.object_repository import ObjectRepository
from astrosolver.parser import (
    EquationMatch,
    FactLookupIntent,
    ParsedQuestion,
)
from astrosolver.ranking import (
    DEFAULT_RANKING_CONFIG,
    has_content_support,
    lexical_tokens,
    normalize_term,
    rank_documents,
)
from astrosolver.retrieval import (
    EquationRecord,
    KnowledgeResult,
    KnowledgeRetriever,
)
from astrosolver.source_documents import SourceTextMatch, search_source_text

_QUALITATIVE_PROMPT = re.compile(
    r"\b(?:why|describe|explain|define|"
    r"how\s+(?:does|do|can|is|are)|"
    r"what\s+(?:(?:\w+\s+)?(?:causes|happens|makes)|"
    r"\w+\s+(?:is|are))|"
    r"compare|contrast|difference|versus|vs\.?)\b"
)
_QUALITATIVE_STOP_WORDS = frozenset(
    {
        "a", "about", "after", "all", "also", "an", "and", "are", "as",
        "at", "be", "because", "been", "before", "being", "but", "by",
        "can", "could", "did", "do", "does", "during", "for", "from",
        "has", "have", "how", "if", "in", "into", "is", "it", "its",
        "may", "might", "of", "on", "or", "our", "should", "so", "than",
        "that", "the", "their", "these", "this", "those", "through", "to",
        "under", "was", "were", "what", "when", "where", "which", "who",
        "why", "will", "with", "would",
    }
)


@dataclass(frozen=True)
class SolverHandoff:
    id: int
    name: str


@dataclass(frozen=True)
class AbstentionContext:
    reason: str
    recognized_pieces: tuple[str, ...]
    missing_pieces: tuple[str, ...]
    graph_pivots: tuple[str, ...]
    solver_handoff: SolverHandoff | None


@dataclass(frozen=True)
class ServiceResponse:
    status: str
    knowledge: KnowledgeResult
    calculation: CalculationResult | None = None
    clarification_prompt: str | None = None
    fact_lookup_answer: str | None = None
    qualitative_answer: str | None = None
    calculation_context: str | None = None
    solver_suggestion: "SolverSuggestion | None" = None
    abstention_context: AbstentionContext | None = None


@dataclass(frozen=True)
class SolverSuggestion:
    equation_id: int
    equation_name: str
    formula: str
    verification_status: str
    known_values: dict[str, dict[str, str]]
    target_symbols: tuple[str, ...]
    notes: tuple[str, ...]
    variables: tuple[dict[str, Any], ...]
    assumptions: str | None
    validity_conditions: str | None
    description: str | None


class AstroSolverService:
    """Coordinate deterministic retrieval and explicitly parameterized math."""

    def __init__(
        self,
        connection: sqlite3.Connection,
        *,
        journal_path: str | Path | None = None,
    ) -> None:
        self._connection = connection
        self._journal_path = (
            Path(journal_path)
            if journal_path is not None
            else journal_path_for_connection(connection)
        )
        self._journal = (
            CurationJournal(self._journal_path)
            if self._journal_path is not None
            else None
        )
        if self._journal is not None:
            synchronize_curation_actions(connection, self._journal)

    def answer(
        self,
        question: str,
        *,
        known_values: dict[str, Any] | None = None,
        target_variable: str | None = None,
        equation_id: int | None = None,
        allow_unverified: bool = False,
    ) -> ServiceResponse:
        response = self._answer(
            question,
            known_values=known_values,
            target_variable=target_variable,
            equation_id=equation_id,
            allow_unverified=allow_unverified,
        )
        reason = self._gap_reason(response)
        if self._journal is not None and reason is not None:
            self._journal.record_gap(question, reason)
        return response

    def _answer(
        self,
        question: str,
        *,
        known_values: dict[str, Any] | None = None,
        target_variable: str | None = None,
        equation_id: int | None = None,
        allow_unverified: bool = False,
    ) -> ServiceResponse:
        knowledge = KnowledgeRetriever(
            self._connection,
            journal_path=(
                str(self._journal_path)
                if self._journal_path is not None
                else None
            ),
        ).retrieve(question)
        parsed = knowledge.parsed_question
        fact_intent = parsed.fact_lookup_intent
        explicit_calculation_inputs = (
            bool(known_values)
            or equation_id is not None
            or target_variable is not None
        )
        missing_chunks = (
            ()
            if explicit_calculation_inputs
            else _unrecognized_entity_chunks(
                self._connection,
                parsed.primary_noun_chunks,
            )
        )
        if fact_intent.is_comparison and not (
            parsed.intent == "calculate" and explicit_calculation_inputs
        ):
            missing_chunks = tuple(
                dict.fromkeys(
                    (
                        *missing_chunks,
                        *_unrecognized_comparison_chunks(
                            self._connection,
                            question,
                        ),
                    )
                )
            )
        if missing_chunks:
            context = build_abstention_context(self._connection, question)
            chunk_tokens = {
                token
                for chunk in missing_chunks
                for token in lexical_tokens(chunk)
            }
            framing_terms = {"exist", "found", "i"}
            context = replace(
                context,
                missing_pieces=(
                    *(
                        token
                        for token in context.missing_pieces
                        if token not in chunk_tokens
                        and token not in framing_terms
                    ),
                    *missing_chunks,
                ),
            )
            return _make_abstention_response(
                self._connection,
                knowledge,
                context,
            )
        if fact_intent.is_comparison and not (
            parsed.intent == "calculate" and explicit_calculation_inputs
        ):
            return ServiceResponse(
                status="comparison",
                knowledge=knowledge,
                qualitative_answer=_build_qualitative_answer(
                    knowledge,
                    self._connection,
                ),
            )
        if (
            fact_intent.object_names
            and fact_intent.property_name != "generic"
            and (parsed.intent != "calculate" or not explicit_calculation_inputs)
        ):
            fact_answer = execute_fact_lookup(
                fact_intent,
                ObjectRepository(self._connection),
            )
            return ServiceResponse(
                status="fact_lookup",
                knowledge=knowledge,
                fact_lookup_answer=fact_answer,
            )
        if parsed.intent != "calculate":
            qualitative_answer = _build_qualitative_answer(
                knowledge,
                self._connection,
            )
            if (
                qualitative_answer is not None
                and qualitative_answer.startswith(
                    "No source-backed qualitative explanation"
                )
            ):
                context = build_abstention_context(
                    self._connection, question
                )
                return _make_abstention_response(
                    self._connection,
                    knowledge,
                    context,
                )
            return ServiceResponse(
                status="knowledge",
                knowledge=knowledge,
                qualitative_answer=qualitative_answer,
                solver_suggestion=_make_solver_suggestion(knowledge),
            )

        match = self._select_equation(parsed, equation_id)
        if match is None:
            return ServiceResponse(
                status="clarification_required",
                knowledge=knowledge,
                clarification_prompt=(
                    "No sourced equation matched clearly. Specify the "
                    "relationship or equation you want to use."
                ),
            )
        if equation_id is None and _top_equation_tie(parsed, match):
            tied = tuple(
                item.name
                for item in parsed.equation_matches
                if item.score == match.score
            )
            return ServiceResponse(
                status="clarification_required",
                knowledge=knowledge,
                clarification_prompt=(
                    "Several equations match equally well: "
                    + ", ".join(tied)
                    + ". Specify an equation."
                ),
            )

        selected_target = (
            target_variable
            if target_variable is not None
            else parsed.target_symbol
        )
        if selected_target is None:
            return ServiceResponse(
                status="clarification_required",
                knowledge=knowledge,
                clarification_prompt=(
                    "Specify which variable to calculate."
                ),
            )

        definition = load_equation_definition(
            self._connection,
            match.equation_id,
        )
        result = calculate(
            definition,
            known_values if known_values is not None else {},
            selected_target,
            allow_unverified=allow_unverified,
        )
        return ServiceResponse(
            status=(
                "calculated"
                if result.status == "success"
                else result.status
            ),
            knowledge=knowledge,
            calculation=result,
            calculation_context=_build_calculation_context(
                knowledge,
                result.equation_id,
            ),
        )

    @staticmethod
    def _gap_reason(response: ServiceResponse) -> str | None:
        if response.status == "abstain":
            return "no cited qualitative evidence was retrieved"
        if (
            response.fact_lookup_answer is not None
            and response.fact_lookup_answer.startswith("No verifiable data")
        ):
            return "a requested object property has no sourced measurement"
        if (
            response.qualitative_answer is not None
            and response.qualitative_answer.startswith(
                "No source-backed qualitative explanation"
            )
        ):
            return "no cited qualitative evidence was retrieved"
        if (
            response.status == "comparison"
            and len(response.knowledge.objects) < 2
        ):
            return "fewer than two comparison objects were recognized"
        if (
            response.status == "clarification_required"
            and not response.knowledge.equations
        ):
            return "no local equation candidate was retrieved"
        if (
            response.status == "knowledge"
            and not (
                response.knowledge.objects
                or response.knowledge.concepts
                or response.knowledge.equations
            )
        ):
            return "no local knowledge record was retrieved"
        return None

    @staticmethod
    def _select_equation(
        parsed: ParsedQuestion,
        equation_id: int | None,
    ) -> EquationMatch | None:
        if equation_id is not None:
            for match in parsed.equation_matches:
                if match.equation_id == equation_id:
                    return match
            raise ValueError(
                "requested equation is not among the matched database equations"
            )
        return parsed.equation_matches[0] if parsed.equation_matches else None


def _unrecognized_comparison_chunks(
    connection: sqlite3.Connection,
    query: str,
) -> tuple[str, ...]:
    chunks = re.split(
        r"\b(?:to|with|against|and|versus|vs\.?)\b",
        query,
        flags=re.IGNORECASE,
    )
    if len(chunks) < 2:
        return ()

    cleaned_chunks = []
    for chunk in chunks:
        chunk = re.sub(
            r"^\s*(?:compare|contrast|difference\s+between|between)\s+",
            "",
            chunk,
            flags=re.IGNORECASE,
        )
        chunk = _clean_comparison_chunk(chunk)
        normalized = normalize_term(chunk)
        if normalized:
            cleaned_chunks.append((chunk, normalized))
    distinct_chunks = {
        normalized: chunk
        for chunk, normalized in cleaned_chunks
    }
    if len(distinct_chunks) < 2:
        return ()
    known_phrases = _known_entity_phrases(connection)
    return tuple(
        chunk
        for normalized, chunk in distinct_chunks.items()
        if not _entity_chunk_is_known(normalized, known_phrases)
    )


def _clean_comparison_chunk(chunk: str) -> str:
    chunk = re.sub(
        r"^\s*(?:(?:a|an|the|these|those|this)\s+)+",
        "",
        chunk,
        flags=re.IGNORECASE,
    )
    chunk = re.sub(r"^\s*how\s+heavy\s+", "", chunk, flags=re.IGNORECASE)
    chunk = re.sub(
        r"^\s*(?:(?:apparent|absolute|intrinsic|visual|angular|physical)\s+)*"
        r"(?:distance|mass|luminosity|brightness|temperature|size|radius|"
        r"period|velocity|age|magnitude|morphology)\s+(?:of|from)\s+",
        "",
        chunk,
        flags=re.IGNORECASE,
    )
    return chunk.strip(" \t\n.,?!;:")


def _unrecognized_entity_chunks(
    connection: sqlite3.Connection,
    chunks: tuple[str, ...],
) -> tuple[str, ...]:
    known_phrases = _known_entity_phrases(connection)
    return tuple(
        chunk
        for chunk in chunks
        if not _entity_chunk_is_known(normalize_term(chunk), known_phrases)
        and not _generic_star_typo_matches(chunk, known_phrases)
    )


def _known_entity_phrases(connection: sqlite3.Connection) -> set[str]:
    return {
        normalize_term(row[0])
        for row in connection.execute(
            """
            SELECT name FROM concepts
            UNION
            SELECT term FROM synonyms
            UNION
            SELECT primary_name FROM astronomical_objects
            UNION
            SELECT alias FROM object_aliases
            UNION
            SELECT name FROM equations
            UNION
            SELECT name FROM variables
            """
        )
        if row[0]
    }


def _entity_chunk_is_known(
    normalized_chunk: str,
    known_phrases: set[str],
) -> bool:
    return normalized_chunk in known_phrases


def _generic_star_typo_matches(
    chunk: str,
    known_phrases: set[str],
) -> bool:
    """Allow a close single-token spelling error before the generic star noun."""
    head = re.sub(r"\s+stars?$", "", normalize_term(chunk))
    if len(head.split()) != 1 or len(head) < 4:
        return False
    known_words = {
        word
        for phrase in known_phrases
        for word in phrase.split()
        if len(word) >= 4
    }
    return any(
        SequenceMatcher(None, head, word).ratio() >= 0.82
        for word in known_words
    )


def _make_abstention_response(
    connection: sqlite3.Connection,
    knowledge: KnowledgeResult,
    context: AbstentionContext,
) -> ServiceResponse:
    solver_suggestion = None
    if context.solver_handoff is not None:
        equation = _load_equation_record(connection, context.solver_handoff.id)
        solver_suggestion = _make_solver_suggestion(
            knowledge,
            equation=equation,
        )
    return ServiceResponse(
        status="abstain",
        knowledge=knowledge,
        qualitative_answer=_format_abstention_message(context),
        solver_suggestion=solver_suggestion,
        abstention_context=context,
    )


def build_abstention_context(
    connection: sqlite3.Connection,
    query: str,
) -> AbstentionContext:
    """Build deterministic partial-match, graph, and equation pivots."""
    concept_rows = connection.execute(
        """
        SELECT concepts.concept_id, concepts.name, synonyms.term
        FROM concepts
        LEFT JOIN synonyms ON synonyms.concept_id = concepts.concept_id
        ORDER BY concepts.concept_id, synonyms.term
        """
    ).fetchall()
    names: dict[int, str] = {}
    documents: dict[int, list[str]] = {}
    for concept_id, name, alias in concept_rows:
        names[concept_id] = name
        terms = documents.setdefault(concept_id, [])
        for term in (name, alias):
            if term and term not in terms:
                terms.append(term)

    scores = rank_documents(query, documents)
    ranked_concepts = sorted(
        (
            (score, names[concept_id], concept_id, matched_terms)
            for concept_id, (score, matched_terms) in scores.items()
            if matched_terms
        ),
        key=lambda item: (-item[0], item[1].casefold(), item[2]),
    )
    recognized = ranked_concepts[:5]
    recognized_ids = {concept_id for _, _, concept_id, _ in recognized}
    matched_query_terms = {
        term.split("~", 1)[0]
        for _, _, _, matched_terms in ranked_concepts
        for term in matched_terms
    }
    missing = tuple(
        dict.fromkeys(
            token
            for token in lexical_tokens(query)
            if (
                token not in matched_query_terms
                and token not in _QUALITATIVE_STOP_WORDS
            )
        )
    )

    pivots: tuple[str, ...] = ()
    if recognized_ids:
        placeholders = ",".join("?" for _ in recognized_ids)
        pivot_rows = connection.execute(
            f"""
            WITH adjacent(concept_id) AS (
                SELECT related_concept_id
                FROM concept_relationships
                WHERE concept_id IN ({placeholders})
                UNION
                SELECT concept_id
                FROM concept_relationships
                WHERE related_concept_id IN ({placeholders})
            )
            SELECT neighbor.concept_id, neighbor.name
            FROM adjacent
            JOIN concepts AS neighbor
              ON neighbor.concept_id = adjacent.concept_id
            WHERE neighbor.concept_id NOT IN ({placeholders})
            ORDER BY neighbor.name COLLATE NOCASE, neighbor.concept_id
            LIMIT 5
            """,
            (
                *sorted(recognized_ids),
                *sorted(recognized_ids),
                *sorted(recognized_ids),
            ),
        ).fetchall()
        pivots = tuple(name for _concept_id, name in pivot_rows)

    return AbstentionContext(
        reason="out_of_scope",
        recognized_pieces=tuple(name for _, name, _, _ in recognized),
        missing_pieces=missing,
        graph_pivots=pivots,
        solver_handoff=_match_quantitative_solver(connection, query),
    )


def _format_abstention_message(context: AbstentionContext) -> str:
    missing = ", ".join(context.missing_pieces) or "the requested details"
    recognized = ", ".join(context.recognized_pieces) or "no matching concepts"
    return (
        f"I am missing verified data on {missing}, but I do have information "
        f"on {recognized}."
    )


def _match_quantitative_solver(
    connection: sqlite3.Connection,
    query: str,
) -> SolverHandoff | None:
    equation_rows = connection.execute(
        """
        SELECT equation_id, name, description, assumptions,
               validity_conditions
        FROM equations
        ORDER BY equation_id
        """
    ).fetchall()
    documents: dict[int, list[str]] = {}
    names: dict[int, str] = {}
    for equation_id, name, description, assumptions, validity in equation_rows:
        names[equation_id] = name
        documents[equation_id] = [
            text for text in (name, description, assumptions, validity) if text
        ]
    for equation_id, symbol, name, description in connection.execute(
        """
        SELECT equation_id, symbol, name, description
        FROM variables
        ORDER BY equation_id, variable_id
        """
    ):
        documents[equation_id].extend(
            text for text in (symbol, name, description) if text
        )

    if not documents:
        return None
    conservative_config = replace(
        DEFAULT_RANKING_CONFIG,
        minimum_score=6.0,
    )
    scores = rank_documents(
        query,
        documents,
        config=conservative_config,
    )
    name_scores = rank_documents(
        query,
        {equation_id: (name,) for equation_id, name in names.items()},
    )
    candidates = []
    for equation_id, (score, matched_terms) in scores.items():
        name_match = name_scores.get(equation_id)
        distinct_terms = {
            term.split("~", 1)[0] for term in matched_terms
        }
        if (
            name_match is None
            or len(distinct_terms) < 2
            or len(
                {
                    term.split("~", 1)[0]
                    for term in name_match[1]
                }
            ) < 2
        ):
            continue
        candidates.append((score, equation_id))
    candidates.sort(key=lambda item: (-item[0], item[1]))
    if not candidates or (
        len(candidates) > 1 and candidates[0][0] == candidates[1][0]
    ):
        return None
    return SolverHandoff(candidates[0][1], names[candidates[0][1]])


def _load_equation_record(
    connection: sqlite3.Connection,
    equation_id: int,
) -> EquationRecord:
    row = connection.execute(
        """
        SELECT name, formula, expression, assumptions, validity_conditions,
               verification_status, description
        FROM equations
        WHERE equation_id = ?
        """,
        (equation_id,),
    ).fetchone()
    if row is None:
        raise LookupError(f"equation {equation_id} was not found")
    variables = tuple(
        {
            "symbol": symbol,
            "name": name,
            "description": description,
            "unit": unit,
            "can_be_unknown": bool(can_be_unknown),
        }
        for symbol, name, description, unit, can_be_unknown in connection.execute(
            """
            SELECT symbol, name, description, unit, can_be_unknown
            FROM variables
            WHERE equation_id = ?
            ORDER BY variable_id
            """,
            (equation_id,),
        )
    )
    return EquationRecord(
        equation_id=equation_id,
        name=row[0],
        formula=row[1],
        expression=row[2],
        assumptions=row[3],
        validity_conditions=row[4],
        verification_status=row[5],
        variables=variables,
        sources=(),
        description=row[6],
    )

def _build_qualitative_answer(
    knowledge: KnowledgeResult,
    connection: sqlite3.Connection,
) -> str | None:
    """Compose cited notes from curated records and permitted indexed pages."""
    if _QUALITATIVE_PROMPT.search(
        knowledge.parsed_question.normalized_text
    ) is None:
        return None

    excerpts = _find_qualitative_source_excerpts(knowledge, connection)
    leading_evidence: list[str] = []
    leading_subjects: list[str] = []
    for leading_concept in knowledge.concepts[:3]:
        leading_subjects.append(leading_concept.name)
        leading_evidence.extend(
            text
            for text in (
                leading_concept.name,
                leading_concept.description,
                leading_concept.detailed_explanation,
            )
            if text
        )
    for leading_object in knowledge.objects:
        leading_evidence.append(leading_object.primary_name)
        leading_subjects.append(leading_object.primary_name)
        description = leading_object.attributes.get("description")
        if description:
            leading_evidence.append(description)
    for leading_equation in knowledge.equations[:2]:
        leading_subjects.append(leading_equation.name)
        leading_evidence.extend(
            text
            for text in (
                leading_equation.name,
                leading_equation.description,
                leading_equation.assumptions,
                leading_equation.validity_conditions,
            )
            if text
        )
    if knowledge.curated_claims:
        leading_claim = knowledge.curated_claims[0]
        leading_evidence.extend((leading_claim.subject, leading_claim.text))
        leading_subjects.append(leading_claim.subject)
    leading_evidence.extend(excerpts)
    if not has_content_support(
        knowledge.parsed_question.normalized_text,
        leading_evidence,
        subject_texts=leading_subjects,
    ):
        return (
            "No source-backed qualitative explanation was found in the "
            "local records. Add a sourced concept or object description, or "
            "index a source whose reuse is permitted."
        )

    direct_sections: list[str] = []
    related_sections: list[str] = []
    derived_sections: list[str] = []
    included_concept_ids = set()
    included_direct_concepts = 0
    for concept in knowledge.concepts:
        if not has_content_support(
            knowledge.parsed_question.normalized_text,
            tuple(
                text
                for text in (
                    concept.name,
                    concept.description,
                    concept.detailed_explanation,
                )
                if text
            ),
            minimum_coverage=0.35,
            minimum_supported_terms=2,
        ):
            continue
        if included_direct_concepts >= 2:
            break
        included_direct_concepts += 1
        included_concept_ids.add(concept.concept_id)
        statements = tuple(
            dict.fromkeys(
                text.strip()
                for text in (
                    concept.description,
                    concept.detailed_explanation,
                )
                if text and text.strip()
            )
        )
        citations = _format_source_references(
            tuple(
                source
                for source in concept.sources
                if source.role != "synonym"
            )
        )
        if statements and citations:
            direct_sections.append(
                f"{concept.name}: {' '.join(statements)}\n"
                f"Sources: {citations}"
            )
        for relationship in concept.relationships:
            if relationship.relationship_type.casefold() in {
                "contradicts",
                "disagrees_with",
                "inconsistent_with",
            }:
                continue
            left, right = (
                (concept.name, relationship.related_concept_name)
                if relationship.direction == "outgoing"
                else (relationship.related_concept_name, concept.name)
            )
            description = (
                f" {relationship.description}"
                if relationship.description
                else ""
            )
            citation = _format_source_references((relationship.source,))
            direct_sections.append(
                f"Sourced relationship: {left} "
                f"--{relationship.relationship_type}--> {right}."
                f"{description} Source: {citation}"
            )

    for astronomical_object in knowledge.objects[:3]:
        description = astronomical_object.attributes.get("description")
        citations = _format_source_references(
            tuple(
                source
                for source in astronomical_object.sources
                if source.role not in {"alias", "measurement"}
            )
        )
        if description and citations:
            direct_sections.append(
                f"{astronomical_object.primary_name}: {description}\n"
                f"Sources: {citations}"
            )
        for association in astronomical_object.concept_associations:
            concept = association.concept
            source = (
                _format_source_references((association.source,))
                if association.source is not None
                else ""
            )
            if source:
                direct_sections.append(
                    f"Sourced classification: "
                    f"{astronomical_object.primary_name} "
                    f"--{association.relationship_type}--> {concept.name}. "
                    f"Source: {source}"
                )
            if concept.concept_id in included_concept_ids:
                continue
            included_concept_ids.add(concept.concept_id)
            statements = tuple(
                dict.fromkeys(
                    text.strip()
                    for text in (
                        concept.description,
                        concept.detailed_explanation,
                    )
                    if text and text.strip()
                )
            )
            concept_citations = _format_source_references(
                tuple(
                    reference
                    for reference in concept.sources
                    if reference.role != "synonym"
                )
            )
            if statements and concept_citations:
                direct_sections.append(
                    f"{concept.name}: {' '.join(statements)}\n"
                    f"Sources: {concept_citations}"
                )
        for relationship in astronomical_object.relationships:
            description = relationship.get("description")
            citation = relationship.get("citation")
            if description and citation:
                related = relationship.get("related_object")
                relationship_type = relationship.get("relationship_type")
                label = " ".join(
                    value
                    for value in (related, relationship_type)
                    if value
                )
                direct_sections.append(
                    f"{astronomical_object.primary_name}"
                    f"{f' - {label}' if label else ''}: {description}\n"
                    f"Source: {citation}"
                )

    for equation in knowledge.equations[:3]:
        details = tuple(
            dict.fromkeys(
                text.strip()
                for text in (equation.description,)
                if text and text.strip()
            )
        )
        citations = _format_source_references(
            tuple(
                source
                for source in equation.sources
                if not source.role.startswith("constant ")
            )
        )
        if details and citations:
            direct_sections.append(
                f"{equation.name}: {' '.join(details)}\n"
                f"Sources: {citations}"
            )

    for claim in knowledge.curated_claims:
        locator = ", ".join(
            f"{label} {value}"
            for label, value in (
                ("p.", claim.page),
                ("chapter", claim.chapter),
                ("section", claim.section),
            )
            if value
        )
        citation = (
            f"{claim.source_citation} ({locator})"
            if locator
            else claim.source_citation
        )
        direct_sections.append(
            f"Human-approved claim for {claim.subject}: {claim.text}\n"
            f"Source: {citation}"
        )

    for inference in knowledge.derived_inferences:
        citations = _format_source_references(
            tuple(premise.source for premise in inference.premises)
        )
        derived_sections.append(
            f"{inference.subject} --{inference.relationship_type}--> "
            f"{inference.object} "
            f"(rule: {inference.rule_name}). Premise sources: {citations}"
        )

    for edge in knowledge.reported_disagreements:
        related_sections.append(
            f"Reported disagreement: {edge.source_concept} "
            f"--{edge.relationship_type}--> {edge.target_concept}. "
            f"{edge.description or ''} Source: "
            f"{_format_source_references((edge.source,))}"
        )

    for edge in knowledge.related_edges:
        related_sections.append(
            f"{edge.source_concept} --{edge.relationship_type}--> "
            f"{edge.target_concept}. {edge.description or ''} "
            f"[activation {edge.activation:.2f}, {edge.hop_count} hops]. "
            f"Source: {_format_source_references((edge.source,))}"
        )

    if excerpts:
        related_sections.append("Indexed source excerpts:\n" + "\n".join(excerpts))

    if direct_sections or derived_sections or related_sections:
        heading = (
            "Source-backed comparison notes:"
            if knowledge.parsed_question.intent == "compare"
            else "Source-backed explanation:"
        )
        sections = []
        if direct_sections:
            sections.append(
                "Direct evidence:\n\n" + "\n\n".join(direct_sections)
            )
        if derived_sections:
            sections.append(
                "Derived inference (explicit rule, cited premises):\n\n"
                + "\n\n".join(derived_sections)
            )
        if related_sections:
            sections.append(
                "Related context (not itself a direct answer):\n\n"
                + "\n\n".join(related_sections)
            )
        return f"{heading}\n\n" + "\n\n".join(sections)
    if knowledge.parsed_question.intent == "explain":
        return (
            "No source-backed qualitative explanation was found in the "
            "local records. Add a sourced concept or object description, or "
            "index a source whose reuse is permitted."
        )
    return None


def _make_solver_suggestion(
    knowledge: KnowledgeResult,
    *,
    equation: EquationRecord | None = None,
) -> SolverSuggestion | None:
    if equation is None:
        matches = knowledge.parsed_question.equation_matches
        if not matches or (
            len(matches) > 1 and matches[0].score == matches[1].score
        ):
            return None
        equation = next(
            (
                candidate
                for candidate in knowledge.equations
                if candidate.equation_id == matches[0].equation_id
            ),
            None,
        )
        if equation is None:
            return None

    variables = {
        str(variable["symbol"]): variable
        for variable in equation.variables
    }
    known_values: dict[str, dict[str, str]] = {}
    notes: list[str] = []
    assignment_pattern = re.compile(
        r"(?<![\w])(?P<symbol>[A-Za-z][A-Za-z0-9_]*)\s*=\s*$"
    )
    for quantity in knowledge.parsed_question.quantities:
        if quantity.ambiguity is not None:
            notes.append(
                f"Value {quantity.raw_value!r} was not prefilled because its "
                "unit is ambiguous."
            )
            continue
        context = knowledge.parsed_question.original_text[
            max(0, quantity.start - 32):quantity.start
        ]
        assignment = assignment_pattern.search(context)
        if assignment is None:
            continue
        symbol = assignment.group("symbol")
        variable = variables.get(symbol)
        if variable is None or not variable.get("unit"):
            notes.append(
                f"Value {symbol}={quantity.value} was not prefilled because "
                "the symbol is not a unit-declared variable in this equation."
            )
            continue
        source_unit = quantity.normalized_unit or "dimensionless"
        if (
            quantity.normalized_unit is None
            and variable["unit"] != "dimensionless"
        ):
            notes.append(
                f"Value {symbol}={quantity.value} was not prefilled because "
                "a unit is required."
            )
            continue
        try:
            converted_value = convert_unit(
                quantity.value,
                source_unit,
                variable["unit"],
            )
        except ValueError:
            notes.append(
                f"Value {symbol}={quantity.value} {source_unit} was not "
                f"prefilled because it is incompatible with {variable['unit']}."
            )
            continue
        known_values[symbol] = {
            "value": converted_value,
            "unit": variable["unit"],
        }

    targets = tuple(
        str(variable["symbol"])
        for variable in equation.variables
        if variable.get("can_be_unknown")
    )
    if equation.verification_status == "unverified":
        notes.append(
            "This equation is unverified and is blocked for ordinary "
            "calculation."
        )
    return SolverSuggestion(
        equation_id=equation.equation_id,
        equation_name=equation.name,
        formula=equation.formula,
        verification_status=equation.verification_status,
        known_values=known_values,
        target_symbols=targets,
        notes=tuple(notes),
        variables=equation.variables,
        assumptions=equation.assumptions,
        validity_conditions=equation.validity_conditions,
        description=equation.description,
    )


def _build_calculation_context(
    knowledge: KnowledgeResult,
    equation_id: int,
) -> str:
    equation = next(
        (
            record
            for record in knowledge.equations
            if record.equation_id == equation_id
        ),
        None,
    )
    if equation is None:
        return (
            "Computed result is separate from historical source facts. "
            "Equation assumptions and validity notes were unavailable."
        )
    details = [
        "Formula provenance (metadata, not a separate observation):",
        f"Equation: {equation.name} ({equation.formula})",
        f"Verification status: {equation.verification_status}",
    ]
    if equation.assumptions:
        details.append(f"Assumptions: {equation.assumptions}")
    if equation.validity_conditions:
        details.append(f"Validity regime: {equation.validity_conditions}")
    if equation.description:
        details.append(f"Scientific context: {equation.description}")
    citations = tuple(
        dict.fromkeys(source.citation for source in equation.sources)
    )
    if citations:
        details.append("Formula sources and standards: " + "; ".join(citations))
    else:
        details.append("Formula source metadata is unavailable.")
    return "\n".join(details)


def _find_qualitative_source_excerpts(
    knowledge: KnowledgeResult,
    connection: sqlite3.Connection,
) -> list[str]:
    queries = tuple(
        dict.fromkeys(
            [
                *(concept.name for concept in knowledge.concepts[:5]),
                *(obj.primary_name for obj in knowledge.objects[:3]),
                *(
                    association.concept.name
                    for obj in knowledge.objects[:3]
                    for association in obj.concept_associations
                ),
                *(
                    relationship.related_concept_name
                    for concept in knowledge.concepts[:5]
                    for relationship in concept.relationships
                ),
            ]
        )
    )
    ranked_matches: dict[
        tuple[str, int],
        tuple[int, SourceTextMatch],
    ] = {}
    for query in queries:
        for match in search_source_text(connection, query, limit=2):
            key = (match.document_key, match.page_number)
            previous = ranked_matches.get(key)
            if previous is None or previous[0] < 10:
                ranked_matches[key] = (10, match)

    question_terms = tuple(
        dict.fromkeys(
            word
            for word in re.findall(
                r"[^\W_]+",
                knowledge.parsed_question.normalized_text,
            )
            if word not in _QUALITATIVE_STOP_WORDS
        )
    )[:12]
    if question_terms:
        for match in search_source_text(
            connection,
            " ".join(question_terms),
            limit=30,
            match_any=True,
        ):
            key = (match.document_key, match.page_number)
            excerpt_terms = set(
                re.findall(r"[^\W_]+", match.excerpt.casefold())
            )
            score = 1 + len(excerpt_terms.intersection(question_terms))
            previous = ranked_matches.get(key)
            if previous is None or score > previous[0]:
                ranked_matches[key] = (score, match)

    excerpts = []
    for _, match in sorted(
        ranked_matches.values(),
        key=lambda item: (-item[0], item[1].document_key, item[1].page_number),
    )[:4]:
        locator = f"p. {match.page_number}"
        if match.page_label:
            locator += f" ({match.page_label})"
        if match.section_locator:
            locator += f", {match.section_locator}"
        excerpts.append(
            f"- {match.excerpt[:240]} "
            f"[{match.citation}, {locator}]"
        )
    return excerpts


def _format_source_references(sources: Sequence[Any]) -> str:
    citations = []
    seen = set()
    for source in sources:
        citation = source.citation
        locator = ", ".join(
            f"{label} {value}"
            for label, value in (
                ("p.", source.page),
                ("chapter", source.chapter),
                ("section", source.section),
            )
            if value
        )
        formatted = f"{citation} ({locator})" if locator else citation
        if formatted not in seen:
            seen.add(formatted)
            citations.append(formatted)
    return "; ".join(citations)


def _top_equation_tie(
    parsed: ParsedQuestion,
    selected: EquationMatch,
) -> bool:
    return sum(
        match.score == selected.score
        for match in parsed.equation_matches
    ) > 1


def execute_fact_lookup(
    intent: FactLookupIntent,
    repo: ObjectRepository,
) -> str:
    """Return only stored, sourced object facts matching the requested property."""
    answers: list[str] = []
    for object_name in intent.object_names:
        objects = repo.find_objects_by_name(object_name)
        if len(objects) != 1:
            answers.append(
                f"No verifiable data: object {object_name!r} "
                f"{'was not found' if not objects else 'is ambiguous'}."
            )
            continue
        astronomical_object = objects[0]
        if intent.property_name == "generic":
            answers.append(_format_object_summary(astronomical_object, repo))
            continue

        measurements = [
            measurement
            for measurement in repo.get_object_measurements(
                astronomical_object.object_id
            )
            if measurement.property_name.casefold()
            == intent.property_name.casefold()
        ]
        if not measurements:
            answers.append(
                f"No verifiable data for {intent.property_name} "
                f"for {astronomical_object.primary_name}."
            )
            continue
        for measurement in measurements:
            citation = repo.get_source(measurement.source_id).citation
            answers.append(
                _format_fact_line(
                    astronomical_object.primary_name,
                    measurement,
                    citation,
                )
            )
    return "\n".join(answers) or "No verifiable data: no object was identified."


def generate_comparison_matrix(
    objects: Sequence[Any],
    unit_engine: Any,
    property_name: str | None = None,
) -> dict[str, list[str]]:
    """Build a citation-preserving property matrix using the first available unit."""
    measurements_by_object = [
        _measurements_by_property(obj) for obj in objects
    ]
    properties = sorted(
        {
            prop
            for grouped in measurements_by_object
            for prop in grouped
            if property_name is None
            or prop.casefold() == property_name.casefold()
        }
    )
    matrix = {
        "Property": [
            getattr(obj, "primary_name", getattr(obj, "name", "Unknown object"))
            for obj in objects
        ]
    }
    for prop in properties:
        rows = [grouped.get(prop, []) for grouped in measurements_by_object]
        baseline_unit = next(
            (
                _measurement_value(measurement, "unit")
                for measurements in rows
                for measurement in measurements
                if _measurement_value(measurement, "unit")
            ),
            None,
        )
        cells = [
            (
                "N/A"
                if not measurements
                else " | ".join(
                    _format_comparison_measurement(
                        measurement,
                        baseline_unit,
                        unit_engine,
                    )
                    for measurement in measurements
                )
            )
            for measurements in rows
        ]
        matrix[prop.replace("_", " ").title()] = cells
    return matrix


def _format_object_summary(astronomical_object: Any, repo: ObjectRepository) -> str:
    description = astronomical_object.description or (
        f"Listed as a {astronomical_object.object_type}."
    )
    citations = [
        repo.get_source(link.source_id).citation
        for link in repo.list_object_sources()
        if link.object_id == astronomical_object.object_id
    ]
    if not citations:
        return (
            f"No verifiable summary is available for "
            f"{astronomical_object.primary_name}."
        )
    return (
        f"{astronomical_object.primary_name}: {description} "
        f"Source: {', '.join(dict.fromkeys(citations))}"
    )


def _format_fact_line(
    object_name: str,
    measurement: Any,
    citation: str,
) -> str:
    value = measurement.value
    if measurement.uncertainty_plus is not None or (
        measurement.uncertainty_minus is not None
    ):
        value += (
            f" +{measurement.uncertainty_plus or 'N/A'}"
            f"/-{measurement.uncertainty_minus or 'N/A'}"
        )
    elif measurement.uncertainty is not None:
        value += f" +/- {measurement.uncertainty}"
    value += f" {measurement.unit}"

    qualifiers = []
    for label, field in (
        ("method", measurement.measurement_method),
        ("band", measurement.band),
        ("epoch", measurement.epoch),
        ("verification", measurement.verification_status),
    ):
        if field:
            qualifiers.append(f"{label}: {field}")
    detail = f" ({'; '.join(qualifiers)})" if qualifiers else ""
    return (
        f"{object_name} {measurement.property_name}: {value}{detail} "
        f"| {citation}"
    )


def _measurements_by_property(obj: Any) -> dict[str, list[Any]]:
    measurements = getattr(obj, "measurements", ())
    grouped: dict[str, list[Any]] = {}
    for measurement in measurements:
        prop = _measurement_value(measurement, "property_name")
        if isinstance(prop, str):
            grouped.setdefault(prop.casefold(), []).append(measurement)
    return grouped


def _measurement_value(measurement: Any, name: str) -> Any:
    if isinstance(measurement, Mapping):
        if name == "measurement_method":
            return measurement.get(name, measurement.get("method"))
        return measurement.get(name)
    if name == "measurement_method":
        return getattr(
            measurement,
            name,
            getattr(measurement, "method", None),
        )
    return getattr(measurement, name, None)


def _format_comparison_measurement(
    measurement: Any,
    baseline_unit: str | None,
    unit_engine: Any,
) -> str:
    value = str(_measurement_value(measurement, "value"))
    source_unit = _measurement_value(measurement, "unit")
    if not isinstance(source_unit, str) or baseline_unit is None:
        return "N/A (unit unavailable)"

    converted = source_unit != baseline_unit
    try:
        if converted:
            value = unit_engine.convert(value, source_unit, baseline_unit)
        uncertainty = _format_comparison_uncertainty(
            measurement,
            source_unit,
            baseline_unit,
            unit_engine,
        )
    except ValueError:
        return f"N/A (incompatible units: {source_unit}, {baseline_unit})"

    cell = f"{value}{uncertainty} {baseline_unit}"
    if converted:
        cell += "*"
    qualifiers = []
    for label, field in (
        ("band", "band"),
        ("epoch", "epoch"),
        ("method", "measurement_method"),
        ("verification", "verification_status"),
    ):
        qualifier = _measurement_value(measurement, field)
        if qualifier:
            qualifiers.append(f"{label}={qualifier}")
    if qualifiers:
        cell += f" ({', '.join(qualifiers)})"
    citation = _measurement_value(measurement, "source_citation")
    if citation:
        cell += f" [{citation}]"
    else:
        cell += " [source citation unavailable]"
    return cell


def _format_comparison_uncertainty(
    measurement: Any,
    source_unit: str,
    baseline_unit: str,
    unit_engine: Any,
) -> str:
    plus = _measurement_value(measurement, "uncertainty_plus")
    minus = _measurement_value(measurement, "uncertainty_minus")
    symmetric = _measurement_value(measurement, "uncertainty")
    if plus is not None or minus is not None:
        if source_unit != baseline_unit:
            if plus is not None:
                plus = unit_engine.convert(str(plus), source_unit, baseline_unit)
            if minus is not None:
                minus = unit_engine.convert(str(minus), source_unit, baseline_unit)
        return (
            f" +{plus if plus is not None else 'N/A'}"
            f"/-{minus if minus is not None else 'N/A'}"
        )
    if symmetric is not None:
        if source_unit != baseline_unit:
            symmetric = unit_engine.convert(
                str(symmetric),
                source_unit,
                baseline_unit,
            )
        return f" +/- {symmetric}"
    return ""
