"""Rights-aware local PDF extraction and source-page text search."""

from collections.abc import Iterator
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import sqlite3
import tempfile
from typing import Any

from astrosolver.db.repository import Repository

_REUSE_STATUSES = {"unknown", "conditional", "permitted", "prohibited"}
_WORD = re.compile(r"[^\W_]+", re.UNICODE)
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
SOURCE_INDEXER_VERSION = "2"
_SOURCE_SEARCH_CONFIG = {
    "token_pattern": _WORD.pattern,
    "fallback_excerpt_characters": 320,
    "reuse_status": "permitted",
}


@dataclass(frozen=True)
class ManifestDocument:
    document_key: str
    source_citation: str
    title: str
    filename: str
    relative_path: str | None
    canonical_url: str | None
    sha256: str | None
    license_id: str | None
    reuse_status: str
    reuse_notes: str
    extraction_status: str
    locators: tuple[dict[str, str], ...]


@dataclass(frozen=True)
class SourceManifestReport:
    registered: tuple[str, ...]
    unchanged: tuple[str, ...]
    metadata_only: tuple[str, ...]


@dataclass(frozen=True)
class ExtractedPage:
    page_number: int
    text: str


@dataclass(frozen=True)
class SourceTextMatch:
    document_key: str
    citation: str
    title: str
    filename: str
    canonical_url: str | None
    page_number: int
    page_label: str | None
    section_locator: str | None
    excerpt: str


def read_source_manifest(path: str | Path) -> tuple[ManifestDocument, ...]:
    """Read and validate a version-1 JSON source-document manifest."""
    manifest_path = Path(path)
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"could not read source manifest: {error}") from error
    if not isinstance(payload, dict) or payload.get("manifest_version") != 1:
        raise ValueError("source manifest must have manifest_version 1")
    raw_documents = payload.get("documents")
    if not isinstance(raw_documents, list):
        raise ValueError("source manifest documents must be a list")

    documents = tuple(_parse_manifest_document(item) for item in raw_documents)
    keys = [document.document_key for document in documents]
    if len(set(keys)) != len(keys):
        raise ValueError("source manifest contains duplicate document keys")
    source_files = [
        (document.source_citation, document.filename.casefold())
        for document in documents
    ]
    if len(set(source_files)) != len(source_files):
        raise ValueError("source manifest contains duplicate source filenames")
    return documents


def register_source_manifest(
    connection: sqlite3.Connection,
    manifest_path: str | Path,
) -> SourceManifestReport:
    """Register manifest metadata without copying or extracting source files."""
    manifest = Path(manifest_path)
    documents = read_source_manifest(manifest)
    repository = Repository(connection)
    registered: list[str] = []
    unchanged: list[str] = []
    metadata_only: list[str] = []

    with repository.transaction():
        for document in documents:
            source_row = connection.execute(
                "SELECT source_id FROM sources WHERE citation = ?",
                (document.source_citation,),
            ).fetchone()
            if source_row is None:
                raise LookupError(
                    "source citation in manifest was not found: "
                    f"{document.source_citation}"
                )
            source_id = source_row[0]
            actual_sha256 = _validate_manifest_file(manifest, document)
            locators_json = json.dumps(
                document.locators,
                ensure_ascii=False,
                separators=(",", ":"),
                sort_keys=True,
            )
            existing = connection.execute(
                """
                SELECT document_key, source_id, filename, relative_path, sha256,
                       canonical_url, license_id, reuse_status, reuse_notes,
                       locators_json,
                       extraction_status, page_count
                FROM source_documents
                WHERE document_key = ?
                   OR (source_id = ? AND filename = ?)
                ORDER BY CASE WHEN document_key = ? THEN 0 ELSE 1 END
                LIMIT 1
                """,
                (
                    document.document_key,
                    source_id,
                    document.filename,
                    document.document_key,
                ),
            ).fetchone()
            if existing is not None and (
                existing[1] != source_id or existing[2] != document.filename
            ):
                raise ValueError(
                    f"document key {document.document_key!r} is already "
                    "assigned to different source metadata"
                )

            if existing is None:
                connection.execute(
                    """
                    INSERT INTO source_documents (
                        document_key, source_id, title, filename, relative_path,
                        canonical_url, sha256, license_id, reuse_status,
                        reuse_notes, locators_json, extraction_status
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        document.document_key,
                        source_id,
                        document.title,
                        document.filename,
                        document.relative_path,
                        document.canonical_url,
                        actual_sha256 or document.sha256,
                        document.license_id,
                        document.reuse_status,
                        document.reuse_notes,
                        locators_json,
                        document.extraction_status,
                    ),
                )
                registered.append(document.document_key)
            else:
                (
                    old_key,
                    _,
                    _,
                    old_path,
                    old_sha256,
                    old_canonical_url,
                    old_license,
                    old_reuse_status,
                    old_notes,
                    old_locators,
                    old_extraction_status,
                    old_page_count,
                ) = existing
                expected_sha256 = actual_sha256 or document.sha256
                metadata = (
                    document.title,
                    document.relative_path,
                    document.canonical_url,
                    expected_sha256,
                    document.license_id,
                    document.reuse_status,
                    document.reuse_notes,
                    locators_json,
                )
                previous_metadata = (
                    connection.execute(
                        "SELECT title FROM source_documents WHERE document_key = ?",
                        (old_key,),
                    ).fetchone()[0],
                    old_path,
                    old_canonical_url,
                    old_sha256,
                    old_license,
                    old_reuse_status,
                    old_notes,
                    old_locators,
                )
                if metadata == previous_metadata:
                    unchanged.append(document.document_key)
                    if document.relative_path is None:
                        metadata_only.append(document.document_key)
                    continue

                file_changed = (
                    old_path != document.relative_path
                    or old_sha256 != expected_sha256
                )
                remove_extracted_pages = (
                    file_changed or document.reuse_status != "permitted"
                )
                if remove_extracted_pages:
                    connection.execute(
                        "DELETE FROM source_pages WHERE document_key = ?",
                        (old_key,),
                    )
                extraction_status = (
                    "not_started"
                    if remove_extracted_pages
                    else old_extraction_status
                )
                page_count = None if remove_extracted_pages else old_page_count
                connection.execute(
                    """
                    UPDATE source_documents
                    SET document_key = ?, title = ?, relative_path = ?,
                        canonical_url = ?, sha256 = ?, license_id = ?,
                        reuse_status = ?,
                        reuse_notes = ?, locators_json = ?,
                        extraction_status = ?, page_count = ?,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE document_key = ?
                    """,
                    (
                        document.document_key,
                        document.title,
                        document.relative_path,
                        document.canonical_url,
                        expected_sha256,
                        document.license_id,
                        document.reuse_status,
                        document.reuse_notes,
                        locators_json,
                        extraction_status,
                        page_count,
                        old_key,
                    ),
                )
                registered.append(document.document_key)

            if document.relative_path is None:
                metadata_only.append(document.document_key)

    return SourceManifestReport(
        registered=tuple(registered),
        unchanged=tuple(unchanged),
        metadata_only=tuple(dict.fromkeys(metadata_only)),
    )


def extract_pdf_pages(path: str | Path) -> tuple[ExtractedPage, ...]:
    """Extract selectable text locally; scanned pages are not OCR-processed."""
    return tuple(iter_pdf_pages(path))


def iter_pdf_pages(path: str | Path) -> Iterator[ExtractedPage]:
    """Yield selectable page text incrementally to bound indexing memory."""
    try:
        from pypdf import PdfReader
    except ImportError as error:
        raise RuntimeError(
            "PDF extraction requires the optional dependency; install "
            "astrosolver[sources]"
        ) from error

    reader = PdfReader(str(path), strict=True)
    for index, page in enumerate(reader.pages, start=1):
        yield ExtractedPage(page_number=index, text=page.extract_text() or "")


def index_source_document(
    connection: sqlite3.Connection,
    document_key: str,
    source_directory: str | Path,
) -> int:
    """Extract and transactionally replace page text for an allowed PDF."""
    repository = Repository(connection)
    row = connection.execute(
        """
        SELECT relative_path, sha256, reuse_status
        FROM source_documents
        WHERE document_key = ?
        """,
        (document_key,),
    ).fetchone()
    if row is None:
        raise LookupError(f"source document {document_key!r} was not found")
    relative_path, expected_sha256, reuse_status = row
    if reuse_status != "permitted":
        raise PermissionError(
            "source text extraction is blocked until reuse_status is "
            "'permitted'"
        )
    if relative_path is None:
        raise ValueError("source document has no repository-relative PDF path")
    pdf_path = _resolve_relative_path(Path(source_directory), relative_path)
    if pdf_path.suffix.casefold() != ".pdf":
        raise ValueError("source document path must identify a PDF")
    actual_sha256 = sha256_file(pdf_path)
    if expected_sha256 is not None and actual_sha256 != expected_sha256:
        raise ValueError("source PDF checksum does not match the manifest")
    locator_rows = connection.execute(
        "SELECT locators_json FROM source_documents WHERE document_key = ?",
        (document_key,),
    ).fetchone()
    if locator_rows is None:
        raise LookupError(f"source document {document_key!r} was not found")
    locators = json.loads(locator_rows[0])

    with repository.transaction():
        current = connection.execute(
            """
            SELECT relative_path, sha256, reuse_status
            FROM source_documents WHERE document_key = ?
            """,
            (document_key,),
        ).fetchone()
        if current != (relative_path, expected_sha256, "permitted"):
            raise RuntimeError(
                "source document metadata changed during extraction"
            )
        connection.execute(
            "DELETE FROM source_pages WHERE document_key = ?",
            (document_key,),
        )
        page_locators = _page_locator_map(locators)
        page_count = 0
        has_text = False
        for page in iter_pdf_pages(pdf_path):
            connection.execute(
                """
                INSERT INTO source_pages (
                    document_key, page_number, section_locator, page_text
                ) VALUES (?, ?, ?, ?)
                """,
                (
                    document_key,
                    page.page_number,
                    page_locators.get(page.page_number),
                    page.text,
                ),
            )
            page_count = page.page_number
            has_text = has_text or bool(page.text.strip())
        if sha256_file(pdf_path) != actual_sha256:
            raise ValueError("source PDF changed while it was being extracted")
        connection.execute(
            """
            UPDATE source_documents
            SET sha256 = ?, page_count = ?, extraction_status = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE document_key = ?
            """,
            (
                actual_sha256,
                page_count,
                "indexed" if has_text else "no_text",
                document_key,
            ),
        )
    _rebuild_source_page_cache(connection)
    return page_count


def search_source_text(
    connection: sqlite3.Connection,
    query: str,
    *,
    limit: int = 20,
    match_any: bool = False,
) -> tuple[SourceTextMatch, ...]:
    """Search indexed pages for all terms or any term with a local fallback."""
    Repository(connection)
    if not isinstance(query, str):
        raise TypeError("source search query must be a string")
    if len(query) > 1024:
        raise ValueError("source search query is limited to 1024 characters")
    if (
        isinstance(limit, bool)
        or not isinstance(limit, int)
        or not 1 <= limit <= 100
    ):
        raise ValueError("source search limit must be between 1 and 100")
    if not isinstance(match_any, bool):
        raise TypeError("source search match_any must be a boolean")
    tokens = tuple(dict.fromkeys(_WORD.findall(query.casefold())))
    if len(tokens) > 32:
        raise ValueError("source search query is limited to 32 distinct terms")
    if not tokens:
        return ()

    has_fts = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = ? AND name = ?",
        ("table", "source_page_fts"),
    ).fetchone() is not None
    operator = " OR " if match_any else " AND "
    if has_fts:
        fts_query = operator.join(f'"{token}"' for token in tokens)
        rows = connection.execute(
            """
            SELECT documents.document_key, sources.citation, documents.title,
                   documents.filename, documents.canonical_url,
                   pages.page_number, pages.page_label,
                   pages.section_locator,
                   snippet(source_page_fts, 0, '', '', ' ... ', 24)
            FROM source_page_fts
            JOIN source_pages AS pages
              ON pages.page_id = source_page_fts.rowid
            JOIN source_documents AS documents
              ON documents.document_key = pages.document_key
            JOIN sources ON sources.source_id = documents.source_id
            WHERE source_page_fts MATCH ?
            ORDER BY bm25(source_page_fts), documents.document_key,
                     pages.page_number
            LIMIT ?
            """,
            (fts_query, limit),
        ).fetchall()
    else:
        cache = _load_source_page_cache(connection)
        if cache is not None:
            return _search_cached_pages(
                cache,
                tokens,
                limit=limit,
                match_any=match_any,
            )
        conditions = operator.join(
            "pages.page_text LIKE ? COLLATE NOCASE" for _ in tokens
        )
        patterns = tuple(f"%{token}%" for token in tokens)
        rows = connection.execute(
            f"""
            SELECT documents.document_key, sources.citation, documents.title,
                   documents.filename, documents.canonical_url,
                   pages.page_number, pages.page_label,
                   pages.section_locator, substr(pages.page_text, 1, 320)
            FROM source_pages AS pages
            JOIN source_documents AS documents
              ON documents.document_key = pages.document_key
            JOIN sources ON sources.source_id = documents.source_id
            WHERE {conditions}
            ORDER BY documents.document_key, pages.page_number
            LIMIT ?
            """,
            (*patterns, limit),
        ).fetchall()
    return tuple(SourceTextMatch(*row) for row in rows)


def _source_page_cache_path(
    connection: sqlite3.Connection,
) -> Path | None:
    row = connection.execute("PRAGMA database_list").fetchone()
    if row is None or not row[2]:
        return None
    database_path = Path(row[2])
    return database_path.with_name(database_path.name + ".source-index.json")


def _source_page_cache_payload(
    connection: sqlite3.Connection,
) -> tuple[str, list[dict[str, Any]]]:
    schema_rows = connection.execute(
        """
        SELECT type, name, sql FROM sqlite_master
        WHERE name IN ('source_documents', 'source_pages')
        ORDER BY type, name
        """
    ).fetchall()
    rows = connection.execute(
        """
        SELECT documents.document_key, sources.citation, documents.title,
               documents.filename, documents.canonical_url, pages.page_number,
               pages.page_label, pages.section_locator, pages.page_text
        FROM source_pages AS pages
        JOIN source_documents AS documents
          ON documents.document_key = pages.document_key
        JOIN sources ON sources.source_id = documents.source_id
        WHERE documents.reuse_status = 'permitted'
        ORDER BY documents.document_key, pages.page_number
        """
    ).fetchall()
    page_records = [
        {
            "document_key": row[0],
            "citation": row[1],
            "title": row[2],
            "filename": row[3],
            "canonical_url": row[4],
            "page_number": row[5],
            "page_label": row[6],
            "section_locator": row[7],
            "page_text": row[8],
        }
        for row in rows
    ]
    fingerprint_payload = {
        "schema_version": connection.execute(
            "PRAGMA user_version"
        ).fetchone()[0],
        "schema": schema_rows,
        "search_config": _SOURCE_SEARCH_CONFIG,
        "indexer_version": SOURCE_INDEXER_VERSION,
        "pages": page_records,
    }
    fingerprint = hashlib.sha256(
        json.dumps(
            fingerprint_payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    return fingerprint, page_records


def _load_source_page_cache(
    connection: sqlite3.Connection,
) -> list[dict[str, Any]] | None:
    cache_path = _source_page_cache_path(connection)
    if cache_path is None:
        return None
    fingerprint, current_pages = _source_page_cache_payload(connection)
    try:
        payload = json.loads(cache_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        payload = None
    except json.JSONDecodeError:
        payload = None
    if (
        isinstance(payload, dict)
        and payload.get("format_version") == 1
        and payload.get("fingerprint") == fingerprint
        and payload.get("indexer_version") == SOURCE_INDEXER_VERSION
        and payload.get("search_config") == _SOURCE_SEARCH_CONFIG
        and payload.get("pages") == current_pages
        and isinstance(payload.get("pages"), list)
    ):
        return payload["pages"]
    _write_source_page_cache(cache_path, fingerprint, current_pages)
    return current_pages


def _rebuild_source_page_cache(connection: sqlite3.Connection) -> None:
    cache_path = _source_page_cache_path(connection)
    if cache_path is None:
        return
    fingerprint, pages = _source_page_cache_payload(connection)
    _write_source_page_cache(cache_path, fingerprint, pages)


def _write_source_page_cache(
    cache_path: Path,
    fingerprint: str,
    pages: list[dict[str, Any]],
) -> None:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "format_version": 1,
        "fingerprint": fingerprint,
        "indexer_version": SOURCE_INDEXER_VERSION,
        "search_config": _SOURCE_SEARCH_CONFIG,
        "pages": pages,
    }
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=cache_path.parent,
            prefix=f".{cache_path.name}.",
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
        os.replace(temporary_path, cache_path)
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()


def _search_cached_pages(
    pages: list[dict[str, Any]],
    tokens: tuple[str, ...],
    *,
    limit: int,
    match_any: bool,
) -> tuple[SourceTextMatch, ...]:
    matches = []
    for page in pages:
        text = str(page["page_text"])
        lowered = text.casefold()
        found = tuple(token.casefold() in lowered for token in tokens)
        if not (any(found) if match_any else all(found)):
            continue
        matches.append(
            SourceTextMatch(
                document_key=page["document_key"],
                citation=page["citation"],
                title=page["title"],
                filename=page["filename"],
                canonical_url=page["canonical_url"],
                page_number=page["page_number"],
                page_label=page["page_label"],
                section_locator=page["section_locator"],
                excerpt=text[: _SOURCE_SEARCH_CONFIG["fallback_excerpt_characters"]],
            )
        )
        if len(matches) >= limit:
            break
    return tuple(matches)


def sha256_file(path: str | Path) -> str:
    """Return a file's SHA-256 checksum using bounded memory."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _parse_manifest_document(raw: Any) -> ManifestDocument:
    if not isinstance(raw, dict):
        raise ValueError("each source manifest document must be an object")
    document_key = _required_string(raw, "document_key")
    source_citation = _required_string(raw, "source_citation")
    title = _required_string(raw, "title")
    filename = _required_string(raw, "filename")
    if PurePosixPath(filename).name != filename or "\\" in filename:
        raise ValueError("filename must be a basename, not a path")
    relative_path = raw.get("relative_path")
    if relative_path is not None and not isinstance(relative_path, str):
        raise ValueError("relative_path must be a string or null")
    if relative_path is not None:
        _validate_relative_path(relative_path)
        if PurePosixPath(relative_path).name != filename:
            raise ValueError("filename must match the relative_path basename")
    checksum = raw.get("sha256")
    if checksum is not None and (
        not isinstance(checksum, str) or _SHA256.fullmatch(checksum) is None
    ):
        raise ValueError("sha256 must be 64 lowercase hexadecimal characters")
    if relative_path is not None and checksum is None:
        raise ValueError("sha256 is required when relative_path is set")
    license_id = raw.get("license_id")
    if license_id is not None and (
        not isinstance(license_id, str) or not license_id.strip()
    ):
        raise ValueError("license_id must be a non-empty string or null")
    canonical_url = raw.get("canonical_url")
    if canonical_url is not None and (
        not isinstance(canonical_url, str) or not canonical_url.strip()
    ):
        raise ValueError("canonical_url must be a non-empty string or null")
    if isinstance(canonical_url, str) and canonical_url.casefold().startswith(
        "file:"
    ):
        raise ValueError("canonical_url must not be a local file URL")
    reuse_status = raw.get("reuse_status", "unknown")
    if not isinstance(reuse_status, str) or reuse_status not in _REUSE_STATUSES:
        raise ValueError(
            "reuse_status must be unknown, conditional, permitted, or prohibited"
        )
    reuse_notes = raw.get("reuse_notes", "")
    if not isinstance(reuse_notes, str):
        raise ValueError("reuse_notes must be a string")
    extraction_status = raw.get("extraction_status", "not_started")
    if extraction_status != "not_started":
        raise ValueError(
            "manifest extraction_status must be 'not_started'; current "
            "indexing state is maintained in the database"
        )
    raw_locators = raw.get("locators", [])
    if not isinstance(raw_locators, list):
        raise ValueError("locators must be a list")
    locators = tuple(_parse_locator(locator) for locator in raw_locators)
    return ManifestDocument(
        document_key=document_key,
        source_citation=source_citation,
        title=title,
        filename=filename,
        relative_path=relative_path,
        canonical_url=canonical_url,
        sha256=checksum,
        license_id=license_id,
        reuse_status=reuse_status,
        reuse_notes=reuse_notes,
        extraction_status=extraction_status,
        locators=locators,
    )


def _parse_locator(raw: Any) -> dict[str, str]:
    if not isinstance(raw, dict):
        raise ValueError("each source locator must be an object")
    allowed = {
        "record_type",
        "record_name",
        "page",
        "chapter",
        "section",
    }
    if set(raw) - allowed:
        raise ValueError("source locator contains an unsupported field")
    if not any(field in raw for field in ("page", "chapter", "section")):
        raise ValueError("source locator must include a page, chapter, or section")
    if not all(
        isinstance(value, str) and value.strip()
        for value in raw.values()
    ):
        raise ValueError("source locator fields must be non-empty strings")
    return dict(raw)


def _required_string(record: dict[str, Any], field: str) -> str:
    value = record.get(field)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value.strip()


def _validate_manifest_file(
    manifest_path: Path,
    document: ManifestDocument,
) -> str | None:
    if document.relative_path is None:
        return None
    file_path = _resolve_relative_path(manifest_path.parent, document.relative_path)
    if file_path.suffix.casefold() != ".pdf":
        raise ValueError("source document path must identify a PDF")
    actual = sha256_file(file_path)
    if document.sha256 is not None and actual != document.sha256:
        raise ValueError(
            f"checksum mismatch for source document {document.document_key!r}"
        )
    return actual


def _resolve_relative_path(directory: Path, relative_path: str) -> Path:
    _validate_relative_path(relative_path)
    root = directory.resolve()
    resolved = (root / Path(*PurePosixPath(relative_path).parts)).resolve()
    if not resolved.is_relative_to(root):
        raise ValueError("source document path escapes its repository directory")
    if not resolved.is_file():
        raise FileNotFoundError(f"source document does not exist: {relative_path}")
    return resolved


def _validate_relative_path(relative_path: str) -> None:
    path = PurePosixPath(relative_path)
    if (
        not relative_path
        or path.is_absolute()
        or "\\" in relative_path
        or ":" in relative_path
        or any(part in {"", ".", ".."} for part in path.parts)
    ):
        raise ValueError("source document path must be a safe relative POSIX path")


def _page_locator_map(locators: list[dict[str, str]]) -> dict[int, str]:
    result: dict[int, list[str]] = {}
    for locator in locators:
        page = locator.get("page")
        section = locator.get("section")
        if page is None or section is None or not page.isdecimal():
            continue
        result.setdefault(int(page), []).append(section)
    return {
        page: "; ".join(dict.fromkeys(sections))
        for page, sections in result.items()
    }
