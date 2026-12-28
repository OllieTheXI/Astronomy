import json

from astrosolver.auditing import audit_database
from astrosolver.db.setup import connect, initialize


def test_audit_reports_orphan_edges_licensing_locator_and_inference_risks():
    connection = connect(":memory:")
    try:
        initialize(connection)
        source_id = connection.execute(
            "INSERT INTO sources (citation) VALUES (?)",
            ("Audit source",),
        ).lastrowid
        first_id = connection.execute(
            "INSERT INTO concepts (name, description) VALUES (?, ?)",
            ("First concept", "Repeated scientific claim."),
        ).lastrowid
        second_id = connection.execute(
            "INSERT INTO concepts (name, description) VALUES (?, ?)",
            ("Second concept", "Repeated scientific claim."),
        ).lastrowid
        connection.execute(
            """
            INSERT INTO concept_relationships (
                concept_id, related_concept_id, relationship_type, source_id
            ) VALUES (?, ?, ?, ?)
            """,
            (first_id, second_id, "subclass-of", source_id),
        )
        connection.execute(
            """
            INSERT INTO source_documents (
                document_key, source_id, title, filename, locators_json
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (
                "broken-doc",
                source_id,
                "Broken document",
                "broken.pdf",
                "not-json",
            ),
        )
        connection.commit()
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute(
            """
            INSERT INTO concept_relationships (
                concept_id, related_concept_id, relationship_type, source_id
            ) VALUES (?, ?, ?, ?)
            """,
            (99991, first_id, "related-to", 99992),
        )
        connection.commit()

        report = audit_database(connection)

        checks = {finding["check"] for finding in report["findings"]}
        assert report["status"] == "issues_found"
        assert {
            "orphan_graph_edge",
            "duplicate_claim",
            "missing_licensing_fields",
            "unverified_inference_input",
            "broken_locator",
        } <= checks
        assert report["finding_counts"]["error"] >= 2
    finally:
        connection.close()


def test_audit_reads_duplicate_claims_from_curation_journal(tmp_path):
    database = connect(":memory:")
    try:
        initialize(database)
        journal = tmp_path / "curation.jsonl"
        event = {
            "event": "approved_claim",
            "subject": "Stellar parallax",
            "text": "Claim text",
            "source_citation": "Audit source",
        }
        journal.write_text(
            "\n".join((json.dumps(event), json.dumps(event))) + "\n",
            encoding="utf-8",
        )

        report = audit_database(database, journal_path=str(journal))

        assert any(
            item["check"] == "duplicate_claim"
            and item["record"].startswith("curation:")
            for item in report["findings"]
        )
    finally:
        database.close()
