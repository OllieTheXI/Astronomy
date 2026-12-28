"""Migration from schema version 4 to version 5."""

import sqlite3
from pathlib import PurePosixPath
from urllib.parse import unquote, urlsplit

from astrosolver.db.schema import (
    V4_TABLES,
    enable_source_fts,
    execute_source_schema,
)


def migrate_v4_to_v5(connection: sqlite3.Connection) -> None:
    """Add portable source-document metadata and remove local file URLs."""
    rows = connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' "
        "AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    existing_tables = {row[0] for row in rows}
    if not V4_TABLES.issubset(existing_tables):
        raise RuntimeError("Version 4 database is missing required tables")

    conflicts = existing_tables & {"source_documents", "source_pages"}
    if conflicts:
        raise RuntimeError(
            "Version 4 database contains conflicting source-document tables: "
            + ", ".join(sorted(conflicts))
        )
    fts_conflicts = connection.execute(
        """
        SELECT type, name FROM sqlite_master
        WHERE name IN (?, ?, ?, ?)
        """,
        (
            "source_page_fts",
            "source_pages_ai",
            "source_pages_ad",
            "source_pages_au",
        ),
    ).fetchall()
    if fts_conflicts:
        raise RuntimeError(
            "Version 4 database contains conflicting source-search objects: "
            + ", ".join(sorted(name for _, name in fts_conflicts))
        )

    execute_source_schema(connection)

    local_sources = connection.execute(
        "SELECT source_id, citation, url FROM sources WHERE url IS NOT NULL"
    ).fetchall()
    for source_id, citation, url in local_sources:
        if not isinstance(url, str) or not url.casefold().startswith("file:"):
            continue
        filename = PurePosixPath(unquote(urlsplit(url).path)).name
        if not filename:
            filename = f"source-{source_id}.pdf"
        connection.execute(
            """
            INSERT INTO source_documents (
                document_key, source_id, title, filename, reuse_status,
                reuse_notes
            ) VALUES (?, ?, ?, ?, 'unknown', ?)
            """,
            (
                f"legacy-source-{source_id}",
                source_id,
                citation,
                filename,
                "Migrated from a local file URL; verify reuse rights and "
                "copy permitted files into the repository source directory "
                "before extraction.",
            ),
        )
        connection.execute(
            "UPDATE sources SET url = NULL WHERE source_id = ?",
            (source_id,),
        )

    enable_source_fts(connection)
