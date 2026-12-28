"""Bounded activation and citation-preserving rules over sourced graph edges."""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
import sqlite3


@dataclass(frozen=True)
class SourcedGraphEdge:
    source_concept_id: int
    source_concept: str
    target_concept_id: int
    target_concept: str
    relationship_type: str
    description: str | None
    source_verification_status: str
    target_verification_status: str
    source: SourceReference
    hop_count: int
    activation: float


@dataclass(frozen=True)
class DerivedInference:
    subject: str
    relationship_type: str
    object: str
    rule_name: str
    premises: tuple[SourcedGraphEdge, ...]


@dataclass(frozen=True)
class GraphReasoning:
    related_edges: tuple[SourcedGraphEdge, ...]
    derived_inferences: tuple[DerivedInference, ...]
    reported_disagreements: tuple[SourcedGraphEdge, ...]


def reason_over_graph(
    connection: sqlite3.Connection,
    seed_concept_ids: set[int],
    *,
    max_hops: int = 2,
    max_nodes: int = 24,
    decay: float = 0.5,
) -> GraphReasoning:
    if not seed_concept_ids:
        return GraphReasoning((), (), ())

    rows = connection.execute(
        """
        SELECT edges.concept_id, source.name,
               edges.related_concept_id, target.name,
               edges.relationship_type, edges.description,
               source.verification_status, target.verification_status,
               sources.source_id, sources.citation, sources.doi, sources.url
        FROM concept_relationships AS edges
        JOIN concepts AS source ON source.concept_id = edges.concept_id
        JOIN concepts AS target
          ON target.concept_id = edges.related_concept_id
        JOIN sources ON sources.source_id = edges.source_id
        ORDER BY edges.concept_id, edges.related_concept_id,
                 edges.relationship_type, edges.source_id
        """
    ).fetchall()
    from astrosolver.retrieval.knowledge import SourceReference

    edges = tuple(
        SourcedGraphEdge(
            source_concept_id=row[0],
            source_concept=row[1],
            target_concept_id=row[2],
            target_concept=row[3],
            relationship_type=row[4],
            description=row[5],
            source_verification_status=row[6],
            target_verification_status=row[7],
            source=SourceReference(
                source_id=row[8],
                citation=row[9],
                doi=row[10],
                url=row[11],
                role="concept relationship",
            ),
            hop_count=0,
            activation=1.0,
        )
        for row in rows
    )
    undirected: dict[int, set[int]] = defaultdict(set)
    for edge in edges:
        undirected[edge.source_concept_id].add(edge.target_concept_id)
        undirected[edge.target_concept_id].add(edge.source_concept_id)

    distances = {concept_id: 0 for concept_id in sorted(seed_concept_ids)}
    queue = deque(sorted(seed_concept_ids))
    while queue and len(distances) < max_nodes:
        concept_id = queue.popleft()
        depth = distances[concept_id]
        if depth >= max_hops:
            continue
        for neighbor in sorted(undirected.get(concept_id, ())):
            if neighbor in distances:
                continue
            distances[neighbor] = depth + 1
            queue.append(neighbor)
            if len(distances) >= max_nodes:
                break

    reachable_edges = tuple(
        SourcedGraphEdge(
            source_concept_id=edge.source_concept_id,
            source_concept=edge.source_concept,
            target_concept_id=edge.target_concept_id,
            target_concept=edge.target_concept,
            relationship_type=edge.relationship_type,
            description=edge.description,
            source_verification_status=edge.source_verification_status,
            target_verification_status=edge.target_verification_status,
            source=edge.source,
            hop_count=max(
                distances.get(edge.source_concept_id, max_hops + 1),
                distances.get(edge.target_concept_id, max_hops + 1),
            ),
            activation=decay ** max(
                distances.get(edge.source_concept_id, max_hops + 1),
                distances.get(edge.target_concept_id, max_hops + 1),
            ),
        )
        for edge in edges
        if edge.source_concept_id in distances
        and edge.target_concept_id in distances
    )
    related_edges = tuple(
        edge
        for edge in reachable_edges
        if edge.source_concept_id not in seed_concept_ids
        and edge.target_concept_id not in seed_concept_ids
    )
    disagreements = tuple(
        edge
        for edge in reachable_edges
        if edge.relationship_type.casefold()
        in {"contradicts", "disagrees_with", "inconsistent_with"}
    )
    return GraphReasoning(
        related_edges=related_edges,
        derived_inferences=_transitive_subclass_inferences(reachable_edges),
        reported_disagreements=disagreements,
    )


def _transitive_subclass_inferences(
    edges: tuple[SourcedGraphEdge, ...],
) -> tuple[DerivedInference, ...]:
    taxonomy_edges = tuple(
        edge
        for edge in edges
        if edge.relationship_type.casefold() in {"is-a", "subclass-of"}
        and edge.source_verification_status == "verified"
        and edge.target_verification_status == "verified"
    )
    inferences: dict[
        tuple[int, str, int],
        DerivedInference,
    ] = {}
    for first in taxonomy_edges:
        for second in taxonomy_edges:
            if (
                first.target_concept_id != second.source_concept_id
                or first.source_concept_id == second.target_concept_id
            ):
                continue
            key = (
                first.source_concept_id,
                "subclass-of",
                second.target_concept_id,
            )
            inferences.setdefault(
                key,
                DerivedInference(
                    subject=first.source_concept,
                    relationship_type="subclass-of",
                    object=second.target_concept,
                    rule_name="transitive_taxonomy_edge",
                    premises=(first, second),
                ),
            )
    return tuple(inferences[key] for key in sorted(inferences))
