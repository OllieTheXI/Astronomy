"""Local, append-only records for gaps, explicit feedback, and approvals."""

from dataclasses import dataclass, replace
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any
import uuid

from astrosolver.ranking import (
    DEFAULT_RANKING_CONFIG,
    normalize_term,
    rank_documents,
)
from astrosolver.ranking_cache import (
    load_or_build_ranking_index,
    ranking_cache_path_for_journal,
)


@dataclass(frozen=True)
class GapSummary:
    query: str
    normalized_query: str
    count: int
    first_seen: str
    last_seen: str


@dataclass(frozen=True)
class ApprovedClaim:
    subject: str
    text: str
    source_citation: str
    source_url: str | None
    page: str | None
    chapter: str | None
    section: str | None
    verification_status: str


class CurationJournal:
    """Keep local curation actions separate from scientific source claims."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def record_gap(self, query: str, reason: str) -> str:
        return self._append(
            {
                "event": "gap",
                "query": query,
                "normalized_query": normalize_term(query),
                "reason": reason,
            }
        )

    def list_gaps(self) -> tuple[GapSummary, ...]:
        grouped: dict[str, dict[str, Any]] = {}
        events = self._read_events()
        undone = {
            event.get("target_event_id")
            for event in events
            if event.get("event") == "undo"
        }
        for event in events:
            if event.get("event_id") in undone:
                continue
            key = event.get("normalized_query")
            if not isinstance(key, str):
                continue
            if event.get("event") == "gap":
                current = grouped.get(key)
                timestamp = event["recorded_at"]
                if current is None or current["resolved"]:
                    grouped[key] = {
                        "query": event["query"],
                        "count": 1,
                        "first_seen": timestamp,
                        "last_seen": timestamp,
                        "resolved": False,
                    }
                else:
                    current["count"] += 1
                    current["last_seen"] = timestamp
                    current["resolved"] = False
            elif event.get("event") == "resolve_gap" and key in grouped:
                grouped[key]["resolved"] = True
            elif event.get("event") == "review_gap" and key in grouped:
                grouped[key]["resolved"] = True
        return tuple(
            GapSummary(
                query=record["query"],
                normalized_query=key,
                count=record["count"],
                first_seen=record["first_seen"],
                last_seen=record["last_seen"],
            )
            for key, record in sorted(grouped.items())
            if not record["resolved"]
        )

    def resolve_gap(self, query: str, note: str) -> str:
        normalized = normalize_term(query)
        if not any(
            gap.normalized_query == normalized for gap in self.list_gaps()
        ):
            raise LookupError("no unresolved matching question was found")
        return self._append(
            {
                "event": "resolve_gap",
                "query": query,
                "normalized_query": normalized,
                "note": note,
                "decision": "approved",
            }
        )

    def reject_gap(self, query: str, note: str) -> str:
        normalized = normalize_term(query)
        if not any(
            gap.normalized_query == normalized for gap in self.list_gaps()
        ):
            raise LookupError("no unresolved matching question was found")
        return self._append(
            {
                "event": "review_gap",
                "query": query,
                "normalized_query": normalized,
                "decision": "rejected",
                "note": note,
            }
        )

    def record_feedback(
        self,
        query: str,
        entity_type: str,
        entity_name: str,
        relevant: bool,
    ) -> None:
        if entity_type not in {"object", "concept", "equation"}:
            raise ValueError("feedback entity type must be object, concept, or equation")
        self._append(
            {
                "event": "feedback",
                "query": query,
                "normalized_query": normalize_term(query),
                "entity_type": entity_type,
                "entity_name": entity_name,
                "relevant": bool(relevant),
            }
        )

    def feedback_adjustment(
        self,
        query: str,
        entity_type: str,
        entity_name: str,
    ) -> float:
        normalized_query = normalize_term(query)
        normalized_name = normalize_term(entity_name)
        adjustment = 0.0
        for event in self._read_events():
            if (
                event.get("event") == "feedback"
                and event.get("normalized_query") == normalized_query
                and event.get("entity_type") == entity_type
                and normalize_term(str(event.get("entity_name", "")))
                == normalized_name
            ):
                adjustment += 1.0 if event.get("relevant") else -1.0
        return max(-2.0, min(2.0, adjustment))

    def record_approval(self, action: str, **details: object) -> str:
        return self._append(
            {"event": "approved_curation", "action": action, **details}
        )

    def record_rejection(self, action: str, **details: object) -> str:
        if action not in {"alias", "claim", "edge"}:
            raise ValueError("rejected action must be alias, claim, or edge")
        return self._append(
            {"event": f"rejected_{action}", "action": action, **details}
        )

    def record_claim(
        self,
        *,
        subject: str,
        text: str,
        source_citation: str,
        source_url: str | None,
        page: str | None = None,
        chapter: str | None = None,
        section: str | None = None,
    ) -> str:
        if not subject.strip() or not text.strip() or not source_citation.strip():
            raise ValueError("claim, subject, and source citation must not be empty")
        return self._append(
            {
                "event": "approved_claim",
                "subject": subject,
                "text": text,
                "source_citation": source_citation,
                "source_url": source_url,
                "page": page,
                "chapter": chapter,
                "section": section,
                "human_approved": True,
                "verification_status": "unverified",
            }
        )

    def approved_claims(
        self,
        subjects: set[str],
        query: str,
    ) -> tuple[ApprovedClaim, ...]:
        normalized_subjects = {normalize_term(subject) for subject in subjects}
        events = self._read_events()
        undone = {
            event.get("target_event_id")
            for event in events
            if event.get("event") == "undo"
        }
        candidates = [
            event
            for event in events
            if event.get("event") == "approved_claim"
            and event.get("event_id") not in undone
            and event.get("human_approved") is True
        ]
        documents = {
            index: (
                str(event.get("subject", "")),
                str(event.get("text", "")),
            )
            for index, event in enumerate(candidates)
        }
        claim_config = replace(DEFAULT_RANKING_CONFIG, minimum_score=0.1)
        ranking_index = load_or_build_ranking_index(
            ranking_cache_path_for_journal(self.path),
            "approved_claims",
            documents,
            fingerprint_context={"journal_path": str(self.path)},
        )
        scores = rank_documents(
            query,
            documents,
            config=claim_config,
            index=ranking_index,
        )
        ranked = sorted(
            (
                index
                for index in scores
                if normalize_term(str(candidates[index].get("subject", "")))
                in normalized_subjects
            ),
            key=lambda index: (-scores[index][0], index),
        )[:5]
        return tuple(
            ApprovedClaim(
                subject=str(candidates[index]["subject"]),
                text=str(candidates[index]["text"]),
                source_citation=str(candidates[index]["source_citation"]),
                source_url=(
                    str(candidates[index]["source_url"])
                    if candidates[index].get("source_url")
                    else None
                ),
                page=candidates[index].get("page"),
                chapter=candidates[index].get("chapter"),
                section=candidates[index].get("section"),
                verification_status=str(
                    candidates[index].get("verification_status", "unverified")
                ),
            )
            for index in ranked
        )

    def reject_claim(self, *, subject: str, text: str, note: str) -> str:
        if not subject.strip() or not text.strip():
            raise ValueError("claim subject and text must not be empty")
        return self.record_rejection(
            "claim",
            subject=subject,
            text=text,
            note=note,
        )

    def reject_alias(self, *, concept: str, term: str, note: str) -> str:
        if not concept.strip() or not term.strip():
            raise ValueError("alias concept and term must not be empty")
        return self.record_rejection(
            "alias",
            concept=concept,
            term=term,
            note=note,
        )

    def reject_edge(
        self,
        *,
        concept: str,
        related_concept: str,
        relationship: str,
        source_citation: str,
        note: str,
    ) -> str:
        if not all(
            value.strip()
            for value in (
                concept,
                related_concept,
                relationship,
                source_citation,
                note,
            )
        ):
            raise ValueError("edge rejection fields must not be empty")
        return self.record_rejection(
            "edge",
            concept=concept,
            related_concept=related_concept,
            relationship=relationship,
            source_citation=source_citation,
            note=note,
        )

    def undo_event(self, event_id: str, note: str) -> dict[str, str]:
        if not event_id.strip() or not note.strip():
            raise ValueError("event ID and undo note must not be empty")
        events = self._read_events()
        target = next(
            (
                event
                for event in events
                if event.get("event_id") == event_id
            ),
            None,
        )
        if target is None:
            raise LookupError(f"curation event {event_id!r} was not found")
        if target.get("event") == "undo":
            raise ValueError("undo events cannot themselves be undone")
        if any(
            event.get("event") == "undo"
            and event.get("target_event_id") == event_id
            for event in events
        ):
            raise ValueError(f"curation event {event_id!r} is already undone")
        if target.get("event") not in {
            "approved_claim",
            "resolve_gap",
            "review_gap",
            "rejected_alias",
            "rejected_claim",
            "rejected_edge",
        } and not (
            target.get("event") == "approved_curation"
            and target.get("action") in {"alias", "edge"}
        ):
            raise ValueError("this curation event cannot be undone")
        undo_id = self._append(
            {
                "event": "undo",
                "target_event_id": event_id,
                "target_event": str(target.get("event")),
                "note": note,
            }
        )
        return {
            "event_id": undo_id,
            "target_event_id": event_id,
            "target_event": str(target.get("event")),
        }

    def audit_events(self) -> tuple[dict[str, Any], ...]:
        return self._read_events()

    def get_event(self, event_id: str) -> dict[str, Any]:
        for event in self._read_events():
            if event.get("event_id") == event_id:
                return event
        raise LookupError(f"curation event {event_id!r} was not found")

    def _append(self, event: dict[str, object]) -> str:
        event_id = str(uuid.uuid4())
        event["event_id"] = event_id
        event["recorded_at"] = datetime.now(timezone.utc).isoformat(
            timespec="seconds"
        )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as journal:
            journal.write(json.dumps(event, ensure_ascii=False, sort_keys=True))
            journal.write("\n")
        return event_id

    def _read_events(self) -> tuple[dict[str, Any], ...]:
        if not self.path.exists():
            return ()
        events = []
        with self.path.open(encoding="utf-8") as journal:
            for line_number, line in enumerate(journal, start=1):
                if not line.strip():
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError as error:
                    raise ValueError(
                        f"invalid curation journal record on line {line_number}"
                    ) from error
                if not isinstance(event, dict):
                    raise ValueError(
                        f"invalid curation journal record on line {line_number}"
                    )
                required_fields = {
                    "gap": ("query", "normalized_query", "reason"),
                    "resolve_gap": ("query", "normalized_query", "note"),
                    "feedback": (
                        "query",
                        "normalized_query",
                        "entity_type",
                        "entity_name",
                        "relevant",
                    ),
                    "approved_claim": (
                        "subject",
                        "text",
                        "source_citation",
                        "human_approved",
                        "verification_status",
                    ),
                    "approved_curation": ("action",),
                    "rejected_alias": ("action", "concept", "term", "note"),
                    "rejected_claim": ("action", "subject", "text", "note"),
                    "rejected_edge": (
                        "action",
                        "concept",
                        "related_concept",
                        "relationship",
                        "source_citation",
                        "note",
                    ),
                    "review_gap": (
                        "query",
                        "normalized_query",
                        "decision",
                        "note",
                    ),
                    "undo": ("target_event_id", "target_event", "note"),
                }
                event_type = event.get("event")
                required = (
                    required_fields.get(event_type)
                    if isinstance(event_type, str)
                    else None
                )
                if (
                    required is None
                    or not isinstance(event.get("recorded_at"), str)
                    or any(field not in event for field in required)
                ):
                    raise ValueError(
                        f"invalid curation journal record on line {line_number}"
                    )
                events.append(event)
        return tuple(events)


def journal_path_for_connection(
    connection: sqlite3.Connection,
) -> Path | None:
    """Place local curation data beside file databases, not memory databases."""
    row = connection.execute("PRAGMA database_list").fetchone()
    if row is None or not row[2]:
        return None
    database_path = Path(row[2])
    return database_path.with_name(database_path.name + ".curation.jsonl")


def synchronize_alias_approvals(
    connection: sqlite3.Connection,
    journal: CurationJournal,
) -> None:
    """Reconcile journaled alias approvals with SQLite after interrupted writes."""
    events = journal.audit_events()
    undone = {
        event.get("target_event_id")
        for event in events
        if event.get("event") == "undo"
    }
    alias_events = [
        event
        for event in events
        if event.get("event") == "approved_curation"
        and event.get("action") == "alias"
        and isinstance(event.get("concept"), str)
        and isinstance(event.get("term"), str)
        and event.get("term", "").strip()
    ]
    created_aliases = {
        (
            str(event["concept"]).casefold(),
            str(event["term"]).casefold(),
        ): (str(event["concept"]), str(event["term"]))
        for event in alias_events
        if event.get("created") is True
    }
    if not created_aliases:
        return

    active_aliases = {
        (
            str(event["concept"]).casefold(),
            str(event["term"]).casefold(),
        )
        for event in alias_events
        if event.get("event_id") not in undone
    }
    with connection:
        for key, (concept_name, term) in created_aliases.items():
            rows = connection.execute(
                "SELECT concept_id, name FROM concepts "
                "WHERE name = ? COLLATE NOCASE",
                (concept_name,),
            ).fetchall()
            if len(rows) != 1:
                raise LookupError(
                    f"concept {concept_name!r} was not found uniquely"
                )
            concept_id = rows[0][0]
            if key in active_aliases:
                matches = connection.execute(
                    "SELECT concept_id FROM synonyms "
                    "WHERE term = ? COLLATE NOCASE",
                    (term,),
                ).fetchall()
                if matches and any(row[0] != concept_id for row in matches):
                    raise ValueError(
                        f"alias {term!r} already maps to a different concept"
                    )
                connection.execute(
                    """
                    INSERT OR IGNORE INTO synonyms (concept_id, term)
                    VALUES (?, ?)
                    """,
                    (concept_id, term),
                )
            else:
                connection.execute(
                    """
                    DELETE FROM synonyms
                    WHERE concept_id = ? AND term = ? COLLATE NOCASE
                    """,
                    (concept_id, term),
                )


def synchronize_curation_actions(
    connection: sqlite3.Connection,
    journal: CurationJournal,
) -> None:
    """Reconcile journaled aliases and graph edges with SQLite."""
    synchronize_alias_approvals(connection, journal)
    events = journal.audit_events()
    undone = {
        event.get("target_event_id")
        for event in events
        if event.get("event") == "undo"
    }
    edge_events = [
        event
        for event in events
        if event.get("event") == "approved_curation"
        and event.get("action") == "edge"
        and all(
            isinstance(event.get(field), str) and event[field].strip()
            for field in (
                "concept",
                "related_concept",
                "relationship",
                "source_citation",
            )
        )
    ]
    created_edges = {
        _edge_event_key(event): event
        for event in edge_events
        if event.get("created") is True
    }
    if not created_edges:
        return
    active_edges = {
        _edge_event_key(event)
        for event in edge_events
        if event.get("event_id") not in undone
    }
    with connection:
        for key, event in created_edges.items():
            source_id = _lookup_id(
                connection,
                "concepts",
                "concept_id",
                "name",
                str(event["concept"]),
            )
            target_id = _lookup_id(
                connection,
                "concepts",
                "concept_id",
                "name",
                str(event["related_concept"]),
            )
            citation_rows = connection.execute(
                "SELECT source_id FROM sources WHERE citation = ? COLLATE NOCASE",
                (event["source_citation"],),
            ).fetchall()
            if len(citation_rows) != 1:
                raise LookupError(
                    f"source citation {event['source_citation']!r} "
                    "was not found uniquely"
                )
            edge = (
                source_id,
                target_id,
                str(event["relationship"]),
                citation_rows[0][0],
            )
            if key in active_edges:
                connection.execute(
                    """
                    INSERT OR IGNORE INTO concept_relationships (
                        concept_id, related_concept_id, relationship_type,
                        source_id, description
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (*edge, event.get("description")),
                )
            else:
                connection.execute(
                    """
                    DELETE FROM concept_relationships
                    WHERE concept_id = ? AND related_concept_id = ?
                      AND relationship_type = ? COLLATE NOCASE
                      AND source_id = ?
                    """,
                    edge,
                )


def _edge_event_key(event: dict[str, Any]) -> tuple[str, str, str, str]:
    return tuple(
        str(event[field]).strip().casefold()
        for field in (
            "concept",
            "related_concept",
            "relationship",
            "source_citation",
        )
    )


def _lookup_id(
    connection: sqlite3.Connection,
    table: str,
    id_column: str,
    name_column: str,
    name: str,
) -> int:
    rows = connection.execute(
        f"SELECT {id_column} FROM {table} "
        f"WHERE {name_column} = ? COLLATE NOCASE",
        (name,),
    ).fetchall()
    if len(rows) != 1:
        raise LookupError(f"{name_column} {name!r} was not found uniquely")
    return rows[0][0]
