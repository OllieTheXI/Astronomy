import hashlib
import json
from pathlib import Path
import sqlite3

import pytest

from astrosolver.db.schema import SCHEMA_VERSION, execute_schema
from astrosolver.db.setup import connect, initialize
from astrosolver.ingestion.seed_loader import load_seed_directory
from astrosolver.source_documents import (
    extract_pdf_pages,
    index_source_document,
    read_source_manifest,
    register_source_manifest,
    search_source_text,
    sha256_file,
)

ROOT = Path(__file__).parents[1]


@pytest.fixture
def connection():
    database = connect(":memory:")
    initialize(database)
    try:
        yield database
    finally:
        database.close()


def _insert_source(connection, citation="Synthetic source"):
    return connection.execute(
        "INSERT INTO sources (citation) VALUES (?)",
        (citation,),
    ).lastrowid


def _manifest_document(
    *,
    source_citation="Synthetic source",
    relative_path=None,
    checksum=None,
    reuse_status="unknown",
):
    return {
        "document_key": "synthetic-document",
        "source_citation": source_citation,
        "title": "Synthetic document",
        "filename": (
            Path(relative_path).name if relative_path else "synthetic.pdf"
        ),
        "relative_path": relative_path,
        "canonical_url": None,
        "sha256": checksum,
        "license_id": "CC0-1.0" if reuse_status == "permitted" else None,
        "reuse_status": reuse_status,
        "reuse_notes": "Generated test fixture.",
        "extraction_status": "not_started",
        "locators": [
            {
                "record_type": "test",
                "record_name": "Synthetic test",
                "page": "1",
                "section": "Synthetic section",
            }
        ],
    }


def _write_manifest(directory, documents):
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "manifest.json"
    path.write_text(
        json.dumps({"manifest_version": 1, "documents": documents}),
        encoding="utf-8",
    )
    return path


def _write_text_pdf(path: Path, text: str) -> None:
    content = f"BT /F1 12 Tf 50 250 Td ({text}) Tj ET".encode("ascii")
    stream = (
        f"<< /Length {len(content)} >>\nstream\n".encode("ascii")
        + content
        + b"\nendstream"
    )
    objects = (
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>"
        ),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        stream,
    )
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for object_number, body in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(f"{object_number} 0 obj\n".encode("ascii"))
        pdf.extend(body)
        pdf.extend(b"\nendobj\n")
    xref_offset = len(pdf)
    pdf.extend(b"xref\n0 6\n0000000000 65535 f \n")
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    pdf.extend(
        b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n"
        + str(xref_offset).encode("ascii")
        + b"\n%%EOF\n"
    )
    path.write_bytes(pdf)


def test_v4_migration_removes_local_uri_and_preserves_source_filename():
    database = connect(":memory:")
    execute_schema(database)
    source_id = database.execute(
        "INSERT INTO sources (citation, url) VALUES (?, ?)",
        (
            "Legacy local PDF source",
            "file:///Users/alice/Downloads/example%20guide.pdf",
        ),
    ).lastrowid
    database.execute("PRAGMA user_version = 4")
    database.commit()

    try:
        initialize(database)

        assert database.execute("PRAGMA user_version").fetchone() == (
            SCHEMA_VERSION,
        )
        assert database.execute(
            "SELECT citation, url FROM sources WHERE source_id = ?",
            (source_id,),
        ).fetchone() == ("Legacy local PDF source", None)
        assert database.execute(
            "SELECT filename, relative_path, reuse_status "
            "FROM source_documents WHERE source_id = ?",
            (source_id,),
        ).fetchone() == ("example guide.pdf", None, "unknown")
        assert database.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        database.close()


def test_v4_migration_rolls_back_on_conflicting_search_schema():
    database = connect(":memory:")
    execute_schema(database)
    database.execute("CREATE TABLE source_page_fts (user_data TEXT)")
    database.execute("PRAGMA user_version = 4")
    database.commit()

    try:
        with pytest.raises(RuntimeError, match="conflicting source-search"):
            initialize(database)
        assert database.execute("PRAGMA user_version").fetchone() == (4,)
        assert database.execute(
            "SELECT name FROM sqlite_master WHERE type = ? AND name = ?",
            ("table", "source_documents"),
        ).fetchone() is None
        assert database.execute(
            "SELECT name FROM sqlite_master WHERE type = ? AND name = ?",
            ("table", "source_page_fts"),
        ).fetchone() == ("source_page_fts",)
    finally:
        database.close()


def test_repository_manifest_registers_portable_metadata_and_is_idempotent(
    connection,
):
    report = load_seed_directory(connection, ROOT / "data" / "seed")
    assert not report.rolled_back, report.invalid_records
    manifest_path = ROOT / "data" / "sources" / "manifest.json"
    expected_documents = len(
        json.loads(manifest_path.read_text(encoding="utf-8"))["documents"]
    )

    first = register_source_manifest(connection, manifest_path)
    second = register_source_manifest(connection, manifest_path)
    assert len(first.registered) == expected_documents
    assert len(first.metadata_only) == expected_documents
    assert len(second.unchanged) == expected_documents
    assert connection.execute(
        "SELECT COUNT(*) FROM source_documents"
    ).fetchone() == (expected_documents,)
    assert connection.execute(
        "SELECT COUNT(*) FROM sources WHERE url LIKE 'file:%'"
    ).fetchone() == (0,)
    dso = connection.execute(
        "SELECT locators_json, reuse_status FROM source_documents "
        "WHERE document_key = ?",
        ("scioly-astronomy-2027-dso-guide",),
    ).fetchone()
    assert "Terzan 5" in dso[0]
    assert dso[1] == "unknown"
    assert connection.execute(
        "SELECT reuse_status FROM source_documents WHERE document_key = ?",
        ("openstax-astronomy-2e-hr-diagram",),
    ).fetchone() == ("conditional",)


def test_manifest_validation_rejects_traversal_and_duplicate_keys(tmp_path):
    traversal = _manifest_document(relative_path="../outside.pdf")
    with pytest.raises(ValueError, match="safe relative POSIX path"):
        read_source_manifest(_write_manifest(tmp_path, [traversal]))

    duplicate = _manifest_document()
    with pytest.raises(ValueError, match="duplicate document keys"):
        read_source_manifest(
            _write_manifest(tmp_path, [duplicate, dict(duplicate)])
        )


def test_manifest_registration_rolls_back_all_rows_on_missing_source(
    connection,
    tmp_path,
):
    _insert_source(connection)
    valid = _manifest_document()
    missing = _manifest_document(source_citation="Missing source")
    missing["document_key"] = "missing-document"
    missing["filename"] = "missing.pdf"
    manifest_path = _write_manifest(tmp_path, [valid, missing])

    with pytest.raises(LookupError, match="was not found"):
        register_source_manifest(connection, manifest_path)
    assert connection.execute(
        "SELECT COUNT(*) FROM source_documents"
    ).fetchone() == (0,)


def test_extraction_is_blocked_until_reuse_is_permitted(
    connection,
    tmp_path,
):
    _insert_source(connection)
    manifest_path = _write_manifest(
        tmp_path,
        [_manifest_document()],
    )
    register_source_manifest(connection, manifest_path)

    with pytest.raises(PermissionError, match="reuse_status"):
        index_source_document(
            connection,
            "synthetic-document",
            tmp_path,
        )


def test_pdf_extraction_indexing_search_and_checksum_are_page_aware(
    connection,
    tmp_path,
):
    pytest.importorskip("pypdf")
    _insert_source(connection)
    pdf_path = tmp_path / "synthetic.pdf"
    _write_text_pdf(pdf_path, "Portable source search example")
    checksum = hashlib.sha256(pdf_path.read_bytes()).hexdigest()
    manifest_path = _write_manifest(
        tmp_path,
        [
            _manifest_document(
                relative_path="synthetic.pdf",
                checksum=checksum,
                reuse_status="permitted",
            )
        ],
    )
    register_source_manifest(connection, manifest_path)

    extracted = extract_pdf_pages(pdf_path)
    assert len(extracted) == 1
    assert "Portable source search example" in extracted[0].text
    assert index_source_document(
        connection,
        "synthetic-document",
        tmp_path,
    ) == 1

    match, = search_source_text(connection, '"portable" example')
    assert match.citation == "Synthetic source"
    assert match.page_number == 1
    assert match.section_locator == "Synthetic section"
    assert "Portable source" in match.excerpt
    assert connection.execute(
        "SELECT sha256, extraction_status, page_count FROM source_documents "
        "WHERE document_key = ?",
        ("synthetic-document",),
    ).fetchone() == (
        sha256_file(pdf_path),
        "indexed",
        1,
    )


def test_search_cache_rebuilds_atomically_when_database_content_changes(
    tmp_path,
):
    database_path = tmp_path / "cache.db"
    connection = connect(database_path)
    try:
        initialize(connection)
        source_id = _insert_source(connection, "Cache source")
        connection.execute(
            """
            INSERT INTO source_documents (
                document_key, source_id, title, filename, license_id,
                reuse_status, reuse_notes, page_count
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "cache-doc",
                source_id,
                "Cache document",
                "cache.pdf",
                "CC0-1.0",
                "permitted",
                "Synthetic cache test",
                1,
            ),
        )
        connection.execute(
            """
            INSERT INTO source_pages (
                document_key, page_number, section_locator, page_text
            ) VALUES (?, ?, ?, ?)
            """,
            ("cache-doc", 1, "Overview", "Cepheid period relation"),
        )
        connection.commit()
        for trigger in (
            "source_pages_ai",
            "source_pages_ad",
            "source_pages_au",
        ):
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        connection.execute("DROP TABLE IF EXISTS source_page_fts")
        connection.commit()

        first = search_source_text(connection, "Cepheid")
        cache_path = database_path.with_name("cache.db.source-index.json")
        initial = json.loads(cache_path.read_text(encoding="utf-8"))
        assert first[0].citation == "Cache source"
        assert initial["format_version"] == 1
        assert initial["indexer_version"]

        connection.execute(
            "UPDATE source_pages SET page_text = ? WHERE document_key = ?",
            ("RR Lyrae calibration", "cache-doc"),
        )
        connection.commit()
        second = search_source_text(connection, "RR Lyrae")
        rebuilt = json.loads(cache_path.read_text(encoding="utf-8"))

        assert second[0].excerpt == "RR Lyrae calibration"
        assert rebuilt["fingerprint"] != initial["fingerprint"]
        assert not tuple(tmp_path.glob(".*.tmp"))
    finally:
        connection.close()


def test_manifest_checksum_mismatch_is_rejected_without_registration(
    connection,
    tmp_path,
):
    _insert_source(connection)
    pdf_path = tmp_path / "synthetic.pdf"
    _write_text_pdf(pdf_path, "Checksum verification")
    manifest_path = _write_manifest(
        tmp_path,
        [
            _manifest_document(
                relative_path="synthetic.pdf",
                checksum="0" * 64,
                reuse_status="permitted",
            )
        ],
    )

    with pytest.raises(ValueError, match="checksum mismatch"):
        register_source_manifest(connection, manifest_path)
    assert connection.execute(
        "SELECT COUNT(*) FROM source_documents"
    ).fetchone() == (0,)


def test_withdrawing_reuse_permission_removes_indexed_text(
    connection,
    tmp_path,
):
    pytest.importorskip("pypdf")
    _insert_source(connection)
    pdf_path = tmp_path / "synthetic.pdf"
    _write_text_pdf(pdf_path, "Permission withdrawal test")
    checksum = sha256_file(pdf_path)
    allowed = _manifest_document(
        relative_path="synthetic.pdf",
        checksum=checksum,
        reuse_status="permitted",
    )
    manifest_path = _write_manifest(tmp_path, [allowed])
    register_source_manifest(connection, manifest_path)
    index_source_document(connection, "synthetic-document", tmp_path)
    assert search_source_text(connection, "withdrawal")

    withdrawn = dict(allowed)
    withdrawn["reuse_status"] = "unknown"
    withdrawn["license_id"] = None
    manifest_path = _write_manifest(tmp_path, [withdrawn])
    register_source_manifest(connection, manifest_path)

    assert search_source_text(connection, "withdrawal") == ()
    assert connection.execute(
        "SELECT extraction_status, page_count FROM source_documents "
        "WHERE document_key = ?",
        ("synthetic-document",),
    ).fetchone() == ("not_started", None)


def test_text_search_falls_back_when_fts5_is_not_available(connection):
    source_id = _insert_source(connection)
    connection.execute(
        """
        INSERT INTO source_documents (
            document_key, source_id, title, filename, reuse_status
        ) VALUES (?, ?, ?, ?, ?)
        """,
        ("fallback-document", source_id, "Fallback", "fallback.pdf", "permitted"),
    )
    connection.execute(
        """
        INSERT INTO source_pages (document_key, page_number, page_text)
        VALUES (?, ?, ?)
        """,
        ("fallback-document", 1, "The deterministic fallback finds this phrase."),
    )
    if connection.execute(
        "SELECT 1 FROM sqlite_master WHERE name = ?",
        ("source_page_fts",),
    ).fetchone():
        for trigger in (
            "source_pages_ai",
            "source_pages_ad",
            "source_pages_au",
        ):
            connection.execute(f"DROP TRIGGER {trigger}")
        connection.execute("DROP TABLE source_page_fts")

    matches = search_source_text(connection, "deterministic phrase")
    assert len(matches) == 1
    assert matches[0].page_number == 1
    assert "deterministic fallback" in matches[0].excerpt


def test_initialization_succeeds_when_sqlite_has_no_fts5(monkeypatch):
    import astrosolver.db.migrations.v4_to_v5 as migration

    monkeypatch.setattr(migration, "enable_source_fts", lambda connection: False)
    database = connect(":memory:")
    try:
        initialize(database)
        source_id = _insert_source(database)
        database.execute(
            """
            INSERT INTO source_documents (
                document_key, source_id, title, filename, reuse_status
            ) VALUES (?, ?, ?, ?, ?)
            """,
            ("no-fts-document", source_id, "No FTS", "no-fts.pdf", "permitted"),
        )
        database.execute(
            """
            INSERT INTO source_pages (document_key, page_number, page_text)
            VALUES (?, ?, ?)
            """,
            ("no-fts-document", 1, "The fallback works without FTS5."),
        )

        matches = search_source_text(database, "fallback FTS5")
        assert len(matches) == 1
        assert matches[0].document_key == "no-fts-document"
        any_term_matches = search_source_text(
            database,
            "astronomy fallback",
            match_any=True,
        )
        assert len(any_term_matches) == 1
        assert any_term_matches[0].document_key == "no-fts-document"
    finally:
        database.close()


def test_source_and_page_deletion_policies_preserve_provenance(connection):
    source_id = _insert_source(connection)
    connection.execute(
        """
        INSERT INTO source_documents (
            document_key, source_id, title, filename
        ) VALUES (?, ?, ?, ?)
        """,
        ("protected-document", source_id, "Protected", "protected.pdf"),
    )
    connection.execute(
        """
        INSERT INTO source_pages (document_key, page_number, page_text)
        VALUES (?, ?, ?)
        """,
        ("protected-document", 1, "Indexed page"),
    )

    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(
            "DELETE FROM sources WHERE source_id = ?",
            (source_id,),
        )
    connection.execute(
        "DELETE FROM source_documents WHERE document_key = ?",
        ("protected-document",),
    )
    assert connection.execute(
        "SELECT COUNT(*) FROM source_pages WHERE document_key = ?",
        ("protected-document",),
    ).fetchone() == (0,)
