"""Atomic persistence for deterministic lexical ranking indexes."""

from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from collections.abc import Mapping, Sequence
from typing import Any

from astrosolver.ranking import (
    DEFAULT_RANKING_CONFIG,
    RankingIndex,
    _STOP_WORDS,
    build_ranking_index,
)

RANKING_INDEXER_VERSION = 1
RANKING_CACHE_FORMAT_VERSION = 1


def ranking_cache_path_for_connection(
    connection: sqlite3.Connection,
) -> Path | None:
    row = connection.execute("PRAGMA database_list").fetchone()
    if row is None or not row[2]:
        return None
    database_path = Path(row[2])
    return database_path.with_name(database_path.name + ".retrieval-index.json")


def ranking_cache_path_for_journal(path: str | Path) -> Path:
    journal_path = Path(path)
    suffix = ".curation.jsonl"
    stem = (
        journal_path.name[:-len(suffix)]
        if journal_path.name.endswith(suffix)
        else journal_path.stem
    )
    return journal_path.with_name(stem + ".retrieval-index.json")


def load_or_build_ranking_index(
    cache_path: Path | None,
    collection: str,
    documents: Mapping[int, Sequence[str]],
    *,
    fingerprint_context: Mapping[str, Any] | None = None,
) -> RankingIndex:
    if cache_path is None:
        return build_ranking_index(documents)
    fingerprint = _fingerprint(collection, documents, fingerprint_context or {})
    payload = _read_cache(cache_path)
    existing_collections = (
        payload.get("collections") if isinstance(payload, dict) else None
    )
    entry = (
        existing_collections.get(collection)
        if isinstance(existing_collections, dict)
        else None
    )
    if isinstance(entry, dict) and entry.get("fingerprint") == fingerprint:
        try:
            return _deserialize_index(entry.get("index"))
        except (KeyError, TypeError, ValueError):
            pass

    index = build_ranking_index(documents)
    if not isinstance(payload, dict):
        payload = {
            "format_version": RANKING_CACHE_FORMAT_VERSION,
            "collections": {},
        }
    if payload.get("format_version") != RANKING_CACHE_FORMAT_VERSION:
        payload = {
            "format_version": RANKING_CACHE_FORMAT_VERSION,
            "collections": {},
        }
    collections = payload.get("collections")
    if not isinstance(collections, dict):
        collections = {}
    collections[collection] = {
        "fingerprint": fingerprint,
        "index": _serialize_index(index),
    }
    _write_cache(
        cache_path,
        {
            "format_version": RANKING_CACHE_FORMAT_VERSION,
            "collections": collections,
        },
    )
    return index


def database_ranking_context(connection: sqlite3.Connection) -> dict[str, Any]:
    schema = connection.execute(
        """
        SELECT type, name, sql
        FROM sqlite_master
        WHERE name NOT LIKE 'sqlite_%'
        ORDER BY type, name
        """
    ).fetchall()
    return {
        "schema_version": connection.execute(
            "PRAGMA user_version"
        ).fetchone()[0],
        "schema": schema,
    }


def _fingerprint(
    collection: str,
    documents: Mapping[int, Sequence[str]],
    context: Mapping[str, Any],
) -> str:
    canonical_documents = [
        [record_id, list(texts)]
        for record_id, texts in sorted(documents.items())
    ]
    payload = {
        "format_version": RANKING_CACHE_FORMAT_VERSION,
        "indexer_version": RANKING_INDEXER_VERSION,
        "ranking_config": asdict(DEFAULT_RANKING_CONFIG),
        "stop_words": sorted(_STOP_WORDS),
        "collection": collection,
        "context": context,
        "documents": canonical_documents,
    }
    return hashlib.sha256(
        json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def _serialize_index(index: RankingIndex) -> dict[str, Any]:
    return {
        "terms_by_id": {
            str(record_id): list(tokens)
            for record_id, tokens in index.terms_by_id.items()
        },
        "normalized_texts_by_id": {
            str(record_id): list(texts)
            for record_id, texts in index.normalized_texts_by_id.items()
        },
        "term_frequencies_by_id": {
            str(record_id): frequencies
            for record_id, frequencies in index.term_frequencies_by_id.items()
        },
        "document_frequencies": index.document_frequencies,
        "average_length": index.average_length,
        "character_ngrams_by_term": {
            term: list(ngrams)
            for term, ngrams in index.character_ngrams_by_term.items()
        },
    }


def _deserialize_index(payload: Any) -> RankingIndex:
    if not isinstance(payload, dict):
        raise ValueError("ranking index must be an object")
    terms_by_id = _int_keyed_string_lists(payload["terms_by_id"])
    normalized_texts_by_id = _int_keyed_string_lists(
        payload["normalized_texts_by_id"]
    )
    raw_frequencies = payload["term_frequencies_by_id"]
    if not isinstance(raw_frequencies, dict):
        raise ValueError("ranking term frequencies must be an object")
    frequencies_by_id: dict[int, dict[str, int]] = {}
    for key, frequencies in raw_frequencies.items():
        if not isinstance(frequencies, dict) or not all(
            isinstance(term, str)
            and isinstance(count, int)
            and not isinstance(count, bool)
            and count > 0
            for term, count in frequencies.items()
        ):
            raise ValueError("ranking term frequencies are invalid")
        frequencies_by_id[int(key)] = frequencies
    raw_document_frequencies = payload["document_frequencies"]
    if not isinstance(raw_document_frequencies, dict) or not all(
        isinstance(term, str)
        and isinstance(count, int)
        and not isinstance(count, bool)
        and count > 0
        for term, count in raw_document_frequencies.items()
    ):
        raise ValueError("ranking document frequencies are invalid")
    raw_ngrams = payload["character_ngrams_by_term"]
    if not isinstance(raw_ngrams, dict):
        raise ValueError("ranking n-gram index must be an object")
    character_ngrams = _string_lists(raw_ngrams)
    average_length = payload["average_length"]
    if not isinstance(average_length, (int, float)) or average_length < 0:
        raise ValueError("ranking average length is invalid")
    record_ids = set(terms_by_id)
    if (
        set(normalized_texts_by_id) != record_ids
        or set(frequencies_by_id) != record_ids
        or any(
            set(frequencies_by_id[record_id])
            != set(terms_by_id[record_id])
            for record_id in record_ids
        )
    ):
        raise ValueError("ranking index components do not align")
    return RankingIndex(
        terms_by_id=terms_by_id,
        normalized_texts_by_id=normalized_texts_by_id,
        term_frequencies_by_id=frequencies_by_id,
        document_frequencies=raw_document_frequencies,
        average_length=float(average_length),
        character_ngrams_by_term=character_ngrams,
    )


def _int_keyed_string_lists(payload: Any) -> dict[int, tuple[str, ...]]:
    if not isinstance(payload, dict):
        raise ValueError("ranking index entries must be an object")
    result = {}
    for key, values in payload.items():
        if not isinstance(values, list) or not all(
            isinstance(value, str) for value in values
        ):
            raise ValueError("ranking index entry must be a string list")
        result[int(key)] = tuple(values)
    return result


def _string_lists(payload: Any) -> dict[str, tuple[str, ...]]:
    result = {}
    for key, values in payload.items():
        if not isinstance(key, str) or not isinstance(values, list) or not all(
            isinstance(value, str) for value in values
        ):
            raise ValueError("ranking n-gram entry must be a string list")
        result[key] = tuple(values)
    return result


def _read_cache(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except json.JSONDecodeError:
        return None


def _write_cache(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as temporary:
            temporary_path = Path(temporary.name)
            json.dump(
                payload,
                temporary,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            )
            temporary.flush()
            os.fsync(temporary.fileno())
        os.replace(temporary_path, path)
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()
