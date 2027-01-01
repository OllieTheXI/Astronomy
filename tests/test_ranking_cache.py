import json
from pathlib import Path

from astrosolver.curation import CurationJournal
from astrosolver.db.setup import connect, initialize
from astrosolver.ingestion.seed_loader import load_seed_directory
from astrosolver.parser import parse_question
from astrosolver import ranking_cache

ROOT = Path(__file__).parents[1]


def test_concept_alias_and_claim_indexes_are_persisted_and_reused(
    tmp_path,
    monkeypatch,
):
    database = tmp_path / "indexed.db"
    connection = connect(database)
    initialize(connection)
    report = load_seed_directory(connection, ROOT / "data" / "seed")
    assert not report.rolled_back

    parse_question(connection, "Define stellar spectroscopy.")
    cache_path = database.with_name("indexed.db.retrieval-index.json")
    cache = json.loads(cache_path.read_text(encoding="utf-8"))
    concept_entry = cache["collections"]["qualitative_concepts"]
    assert "term_frequencies_by_id" in concept_entry["index"]
    assert "document_frequencies" in concept_entry["index"]
    assert "character_ngrams_by_term" in concept_entry["index"]
    assert any(
        "cepheid period brightness relation" in texts
        for texts in concept_entry["index"]["normalized_texts_by_id"].values()
    )

    def fail_if_rebuilt(_documents):
        raise AssertionError("matching ranking index should load from disk")

    monkeypatch.setattr(ranking_cache, "build_ranking_index", fail_if_rebuilt)
    parse_question(connection, "Define stellar spectroscopy.")
    monkeypatch.undo()
    connection.close()

    journal_path = tmp_path / "indexed.db.curation.jsonl"
    journal = CurationJournal(journal_path)
    journal.record_claim(
        subject="Stellar spectroscopy",
        text="Absorption lines identify chemical elements.",
        source_citation="Synthetic spectroscopy source",
        source_url=None,
    )
    claims = journal.approved_claims(
        {"Stellar spectroscopy"},
        "Which lines identify elements?",
    )
    assert claims[0].text == "Absorption lines identify chemical elements."
    cache = json.loads(cache_path.read_text(encoding="utf-8"))
    claim_entry = cache["collections"]["approved_claims"]
    assert "character_ngrams_by_term" in claim_entry["index"]

    monkeypatch.setattr(ranking_cache, "build_ranking_index", fail_if_rebuilt)
    journal.approved_claims(
        {"Stellar spectroscopy"},
        "Which lines identify elements?",
    )
    monkeypatch.undo()


def test_concept_content_changes_invalidate_the_persisted_ranking_index(tmp_path):
    database = tmp_path / "invalidated.db"
    connection = connect(database)
    initialize(connection)
    report = load_seed_directory(connection, ROOT / "data" / "seed")
    assert not report.rolled_back

    parse_question(connection, "Define stellar spectroscopy.")
    cache_path = database.with_name("invalidated.db.retrieval-index.json")
    cache = json.loads(cache_path.read_text(encoding="utf-8"))
    previous_fingerprint = cache["collections"][
        "qualitative_concepts"
    ]["fingerprint"]
    concept_id = connection.execute(
        "SELECT concept_id FROM concepts WHERE name = ?",
        ("Stellar spectroscopy",),
    ).fetchone()[0]
    connection.execute(
        "UPDATE concepts SET detailed_explanation = ? WHERE concept_id = ?",
        ("Changed searchable scientific claim.", concept_id),
    )

    parse_question(connection, "Changed searchable scientific claim.")

    cache = json.loads(cache_path.read_text(encoding="utf-8"))
    assert cache["collections"]["qualitative_concepts"][
        "fingerprint"
    ] != previous_fingerprint
    previous_fingerprint = cache["collections"]["qualitative_concepts"][
        "fingerprint"
    ]
    connection.execute(
        "INSERT INTO synonyms (concept_id, term) VALUES (?, ?)",
        (concept_id, "synthetic spectroscopy alias"),
    )
    parse_question(connection, "Define synthetic spectroscopy alias.")

    cache = json.loads(cache_path.read_text(encoding="utf-8"))
    assert cache["collections"]["qualitative_concepts"][
        "fingerprint"
    ] != previous_fingerprint
    connection.close()
