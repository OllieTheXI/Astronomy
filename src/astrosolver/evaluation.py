"""Deterministic evaluation of local concept retrieval against a golden set."""

from collections.abc import Mapping, Sequence
from dataclasses import asdict
import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

from astrosolver.application.service import build_abstention_context
from astrosolver.parser import parse_question
from astrosolver.ranking import (
    DEFAULT_RANKING_CONFIG,
    RankingConfig,
    has_content_support,
    rank_documents,
)

EVALUATION_MODES = ("lexical-only", "alias-fuzzy", "graph-boosted")
GRAPH_BOOST_WEIGHT = 0.25
DEFAULT_BENCHMARK = (
    Path(__file__).parents[2] / "data" / "evaluation" / "golden_queries.json"
)


def evaluate_benchmark(
    connection: sqlite3.Connection,
    benchmark_path: str | Path = DEFAULT_BENCHMARK,
    *,
    mode: str = "graph-boosted",
) -> dict[str, Any]:
    if mode not in EVALUATION_MODES:
        raise ValueError(f"unsupported evaluation mode {mode!r}")
    try:
        payload = json.loads(Path(benchmark_path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"could not read evaluation benchmark: {error}") from error
    benchmark = _validate_benchmark(payload)
    concepts, aliases, graph = _load_concept_candidates(connection)
    source_ids_by_citation = {
        citation: source_id
        for source_id, citation in connection.execute(
            "SELECT source_id, citation FROM sources"
        )
    }
    source_ids_by_key = {}
    source_key_by_citation = {}
    for source_key, citation in benchmark["sources"].items():
        if citation not in source_ids_by_citation:
            raise ValueError(
                f"benchmark source {source_key!r} is not registered: {citation}"
            )
        source_ids_by_key[source_key] = source_ids_by_citation[citation]
        source_key_by_citation[citation] = source_key
    details = []
    total_required = 0
    total_recalled = 0
    cited_count = 0
    accurate_citations = 0
    expected_abstentions = 0
    true_abstentions = 0
    predicted_abstentions = 0
    intent_matches = 0

    for case in benchmark["queries"]:
        parsed = parse_question(connection, case["query"])
        intents = {label.name for label in parsed.intent_labels}
        expected_intents = set(case["expected_intents"])
        intent_matches += int(expected_intents.issubset(intents))
        ranked = _rank_case(
            connection,
            case["query"],
            concepts,
            aliases,
            graph,
            mode,
        )
        ranked = [
            item
            for item in ranked
            if has_content_support(
                case["query"],
                _candidate_evidence(
                    item,
                    concepts,
                    aliases,
                    include_aliases=mode != "lexical-only",
                ),
                minimum_coverage=0.35,
                minimum_supported_terms=2,
            )
        ]
        leading_evidence = tuple(
            text
            for item in ranked[:3]
            for text in _candidate_evidence(
                item,
                concepts,
                aliases,
                include_aliases=mode != "lexical-only",
            )
        )
        leading_subjects = tuple(
            item["name"] for item in ranked[:3]
        )
        if not has_content_support(
            case["query"],
            leading_evidence,
            subject_texts=leading_subjects,
        ):
            ranked = []
        top = ranked[: benchmark["recall_k"]]
        top_ids = {item["concept_id"] for item in top}
        retrieved_sources = _sources_for_concepts(connection, top_ids)
        cited_ids = {
            item["concept_id"]
            for item in ranked[:2]
        }
        actual_sources = _sources_for_concepts(connection, cited_ids)
        expected_source_keys = set(case["required_source_ids"])
        actual_source_keys = {
            source_key_by_citation[citation]
            for citation, _locator, _source_id in retrieved_sources
            if citation in source_key_by_citation
        }
        recalled = len(expected_source_keys & actual_source_keys)
        total_required += len(expected_source_keys)
        total_recalled += recalled

        expected_locators = case["expected_locators"]
        for citation, locator, _source_id in actual_sources:
            cited_count += 1
            source_key = source_key_by_citation.get(citation)
            expected_locator = expected_locators.get(source_key)
            if expected_locator is not None and _locator_matches(
                locator,
                expected_locator,
            ):
                accurate_citations += 1

        is_abstention = not ranked or not actual_sources
        abstention_context = (
            asdict(build_abstention_context(connection, case["query"]))
            if is_abstention
            else None
        )
        predicted_abstentions += int(is_abstention)
        expected_abstentions += int(case["abstain"])
        true_abstentions += int(case["abstain"] and is_abstention)
        result_payload = {
            "id": case["id"],
            "intents": sorted(intents),
            "ranked_concepts": [
                {
                    "concept_id": item["concept_id"],
                    "name": item["name"],
                    "score": round(item["score"], 8),
                }
                for item in ranked
            ],
            "source_ids": [
                {
                    "source_id": source_id,
                    "source_key": source_key_by_citation.get(citation),
                    "citation": citation,
                    "locator": locator,
                }
                for citation, locator, source_id in actual_sources
            ],
            "abstained": is_abstention,
            "abstention_context": abstention_context,
        }
        output_hash = hashlib.sha256(
            json.dumps(
                result_payload,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
            ).encode("utf-8")
        ).hexdigest()
        details.append(
            {
                **result_payload,
                "expected_source_ids": sorted(
                    source_ids_by_key[source_key]
                    for source_key in expected_source_keys
                ),
                "expected_source_keys": sorted(expected_source_keys),
                "recalled_source_keys": sorted(
                    expected_source_keys & actual_source_keys
                ),
                "abstain_expected": case["abstain"],
                "output_sha256": output_hash,
            }
        )

    recall = total_recalled / total_required if total_required else 1.0
    citation_accuracy = (
        accurate_citations / cited_count if cited_count else 1.0
    )
    abstention_precision = (
        true_abstentions / predicted_abstentions
        if predicted_abstentions
        else 0.0
    )
    return {
        "benchmark_version": benchmark["version"],
        "mode": mode,
        "k": benchmark["recall_k"],
        "metrics": {
            "recall_at_k": round(recall, 6),
            "citation_accuracy": round(citation_accuracy, 6),
            "abstention_precision": round(abstention_precision, 6),
            "intent_accuracy": round(
                intent_matches / len(details) if details else 1.0,
                6,
            ),
            "predicted_abstentions": predicted_abstentions,
            "expected_abstentions": expected_abstentions,
            "cited_source_locators": cited_count,
        },
        "queries": details,
    }


def compare_ablations(
    connection: sqlite3.Connection,
    benchmark_path: str | Path = DEFAULT_BENCHMARK,
) -> dict[str, Any]:
    return {
        mode: evaluate_benchmark(
            connection,
            benchmark_path,
            mode=mode,
        )
        for mode in EVALUATION_MODES
    }


def _validate_benchmark(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict) or payload.get("version") != 1:
        raise ValueError("evaluation benchmark must have version 1")
    sources = payload.get("sources")
    recall_k = payload.get("recall_k")
    queries = payload.get("queries")
    if (
        isinstance(recall_k, bool)
        or not isinstance(recall_k, int)
        or not 1 <= recall_k <= 100
        or not isinstance(queries, list)
        or not queries
        or not isinstance(sources, dict)
        or not all(
            isinstance(key, str)
            and key
            and isinstance(value, str)
            and value
            for key, value in sources.items()
        )
        or len(set(sources.values())) != len(sources)
    ):
        raise ValueError("evaluation benchmark has invalid k or query list")
    seen = set()
    for case in queries:
        if not isinstance(case, dict):
            raise ValueError("each evaluation case must be an object")
        required = {
            "id",
            "category",
            "query",
            "expected_intents",
            "required_source_ids",
            "expected_locators",
            "abstain",
        }
        if not required <= case.keys():
            raise ValueError("evaluation case is missing required fields")
        if (
            not isinstance(case["id"], str)
            or not case["id"]
            or case["id"] in seen
            or not isinstance(case["query"], str)
            or not case["query"]
            or not isinstance(case["expected_intents"], list)
            or not all(isinstance(item, str) for item in case["expected_intents"])
            or not isinstance(case["required_source_ids"], list)
            or not all(
                isinstance(item, str) for item in case["required_source_ids"]
            )
            or not isinstance(case["expected_locators"], dict)
            or not all(
                isinstance(key, str) and isinstance(value, dict)
                for key, value in case["expected_locators"].items()
            )
            or not isinstance(case["abstain"], bool)
        ):
            raise ValueError("evaluation case has invalid field values")
        if set(case["required_source_ids"]) - set(sources):
            raise ValueError("evaluation case references an unknown source ID")
        if set(case["required_source_ids"]) - set(case["expected_locators"]):
            raise ValueError("required source IDs must have locator expectations")
        if case["abstain"] and case["required_source_ids"]:
            raise ValueError("abstention cases cannot require source IDs")
        seen.add(case["id"])
    return payload


def _load_concept_candidates(
    connection: sqlite3.Connection,
) -> tuple[
    dict[int, tuple[str, ...]],
    dict[int, tuple[str, ...]],
    dict[int, tuple[int, ...]],
]:
    concepts = {
        row[0]: tuple(value for value in row[1:] if value)
        for row in connection.execute(
            """
            SELECT concept_id, name, description, detailed_explanation
            FROM concepts ORDER BY concept_id
            """
        )
    }
    aliases: dict[int, list[str]] = {concept_id: [] for concept_id in concepts}
    for concept_id, term in connection.execute(
        "SELECT concept_id, term FROM synonyms ORDER BY concept_id, term"
    ):
        aliases[concept_id].append(term)
    graph: dict[int, set[int]] = {concept_id: set() for concept_id in concepts}
    for source_id, target_id in connection.execute(
        """
        SELECT edges.concept_id, edges.related_concept_id
        FROM concept_relationships AS edges
        JOIN concepts AS source ON source.concept_id = edges.concept_id
        JOIN concepts AS target
          ON target.concept_id = edges.related_concept_id
        WHERE source.verification_status = 'verified'
          AND target.verification_status = 'verified'
        ORDER BY edges.concept_id, edges.related_concept_id
        """
    ):
        graph[source_id].add(target_id)
        graph[target_id].add(source_id)
    return (
        concepts,
        {concept_id: tuple(terms) for concept_id, terms in aliases.items()},
        {
            concept_id: tuple(sorted(neighbors))
            for concept_id, neighbors in graph.items()
        },
    )


def _rank_case(
    connection: sqlite3.Connection,
    query: str,
    concepts: Mapping[int, Sequence[str]],
    aliases: Mapping[int, Sequence[str]],
    graph: Mapping[int, Sequence[int]],
    mode: str,
) -> list[dict[str, Any]]:
    documents = {
        concept_id: (
            *texts,
            *(aliases[concept_id] if mode != "lexical-only" else ()),
        )
        for concept_id, texts in concepts.items()
    }
    config = DEFAULT_RANKING_CONFIG
    if mode == "lexical-only":
        config = RankingConfig(
            phrase_match_weight=config.phrase_match_weight,
            bm25_weight=config.bm25_weight,
            tfidf_weight=config.tfidf_weight,
            character_similarity_weight=0.0,
            fuzzy_similarity_floor=config.fuzzy_similarity_floor,
            minimum_score=config.minimum_score,
            bm25_k1=config.bm25_k1,
            bm25_b=config.bm25_b,
            feedback_weight=config.feedback_weight,
        )
    scores = rank_documents(
        query,
        documents,
        config=config,
        include_fuzzy=mode != "lexical-only",
    )
    direct_seeds = set(scores)
    if mode == "graph-boosted" and direct_seeds:
        for seed_id in sorted(direct_seeds):
            for neighbor_id in graph.get(seed_id, ()):
                if neighbor_id in concepts:
                    prior = scores.get(neighbor_id, (0.0, ()))[0]
                    scores[neighbor_id] = (
                        max(prior, scores[seed_id][0] * GRAPH_BOOST_WEIGHT),
                        (),
                    )
    return [
        {
            "concept_id": concept_id,
            "name": concepts[concept_id][0],
            "score": score,
        }
        for concept_id, (score, _matches) in sorted(
            scores.items(),
            key=lambda item: (-item[1][0], item[0]),
        )
    ]


def _candidate_evidence(
    item: Mapping[str, Any],
    concepts: Mapping[int, Sequence[str]],
    aliases: Mapping[int, Sequence[str]],
    *,
    include_aliases: bool,
) -> tuple[str, ...]:
    concept_id = item["concept_id"]
    return (
        *concepts[concept_id],
        *(aliases[concept_id] if include_aliases else ()),
    )


def _sources_for_concepts(
    connection: sqlite3.Connection,
    concept_ids: set[int],
) -> tuple[tuple[str, dict[str, str], int], ...]:
    if not concept_ids:
        return ()
    placeholders = ",".join("?" for _ in concept_ids)
    rows = connection.execute(
        f"""
        SELECT DISTINCT sources.citation, concept_sources.page,
               concept_sources.chapter, concept_sources.section,
               sources.source_id
        FROM concept_sources
        JOIN sources ON sources.source_id = concept_sources.source_id
        WHERE concept_sources.concept_id IN ({placeholders})
        ORDER BY sources.source_id, concept_sources.page,
                 concept_sources.chapter, concept_sources.section
        """,
        tuple(sorted(concept_ids)),
    ).fetchall()
    return tuple(
        (
            row[0],
            {
                key: value
                for key, value in zip(
                    ("page", "chapter", "section"),
                    row[1:4],
                )
                if value
            },
            row[4],
        )
        for row in rows
    )


def _locator_matches(actual: Mapping[str, str], expected: Mapping[str, str]) -> bool:
    return all(actual.get(key) == value for key, value in expected.items())
