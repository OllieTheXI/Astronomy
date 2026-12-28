from astrosolver.curation import CurationJournal


def test_gap_events_group_by_normalized_query_and_can_be_resolved(tmp_path):
    journal = CurationJournal(tmp_path / "curation.jsonl")
    journal.record_gap("Why are quasars blue?", "no evidence")
    journal.record_gap(" WHY are quasars blue? ", "still no evidence")

    gap, = journal.list_gaps()
    assert gap.count == 2
    assert gap.normalized_query == "why are quasars blue"

    journal.resolve_gap("Why are quasars blue?", "source review completed")
    assert journal.list_gaps() == ()

    journal.record_gap("Why are quasars blue?", "new question")
    assert journal.list_gaps()[0].count == 1


def test_explicit_feedback_is_query_and_record_specific(tmp_path):
    journal = CurationJournal(tmp_path / "curation.jsonl")
    journal.record_feedback(
        "Explain stellar parallax.",
        "concept",
        "Stellar parallax",
        True,
    )
    journal.record_feedback(
        "Explain stellar parallax.",
        "concept",
        "Galaxy distance",
        False,
    )

    assert journal.feedback_adjustment(
        "explain stellar parallax",
        "concept",
        "Stellar parallax",
    ) == 1.0
    assert journal.feedback_adjustment(
        "Explain stellar parallax.",
        "concept",
        "Galaxy distance",
    ) == -1.0
    assert journal.feedback_adjustment(
        "Explain galaxy distance.",
        "concept",
        "Stellar parallax",
    ) == 0.0


def test_approved_claims_are_cited_and_stay_unverified_until_reviewed(tmp_path):
    journal = CurationJournal(tmp_path / "curation.jsonl")
    journal.record_claim(
        subject="Stellar parallax",
        text="A measured annual parallax can support a geometric distance.",
        source_citation="Synthetic primary source",
        source_url="https://example.invalid/paper",
        section="Methods",
    )

    claim, = journal.approved_claims(
        {"Stellar parallax"},
        "How does annual parallax estimate distance?",
    )
    assert claim.source_citation == "Synthetic primary source"
    assert claim.section == "Methods"
    assert claim.verification_status == "unverified"


def test_undo_is_append_only_and_reopens_a_reviewed_gap(tmp_path):
    journal_path = tmp_path / "curation.jsonl"
    journal = CurationJournal(journal_path)
    journal.record_gap("What color is black-hole sound?", "out of scope")
    review_id = journal.reject_gap(
        "What color is black-hole sound?",
        "Not a supported astronomy property.",
    )
    assert journal.list_gaps() == ()

    undo = journal.undo_event(review_id, "Reconsider the scope decision.")

    assert undo["target_event_id"] == review_id
    assert journal.list_gaps()[0].query == (
        "What color is black-hole sound?"
    )
    events = journal.audit_events()
    assert events[-1]["event"] == "undo"
    assert len(journal_path.read_text(encoding="utf-8").splitlines()) == 3


def test_undo_removes_a_curation_claim_from_retrieval(tmp_path):
    journal = CurationJournal(tmp_path / "curation.jsonl")
    claim_id = journal.record_claim(
        subject="Stellar parallax",
        text="A parallax observation supports a geometric distance.",
        source_citation="Synthetic source",
        source_url=None,
    )
    assert journal.approved_claims(
        {"Stellar parallax"},
        "How does parallax work?",
    )

    journal.undo_event(claim_id, "Claim was entered in error.")

    assert journal.approved_claims(
        {"Stellar parallax"},
        "How does parallax work?",
    ) == ()


def test_alias_and_claim_rejections_are_recorded_in_audit_log(tmp_path):
    journal = CurationJournal(tmp_path / "curation.jsonl")
    alias_id = journal.reject_alias(
        concept="Stellar parallax",
        term="misleading alias",
        note="Term is not equivalent.",
    )
    claim_id = journal.reject_claim(
        subject="Stellar parallax",
        text="Unsupported scientific claim.",
        note="No supporting citation.",
    )

    events = journal.audit_events()

    assert events[0]["event"] == "rejected_alias"
    assert events[0]["event_id"] == alias_id
    assert events[1]["event"] == "rejected_claim"
    assert events[1]["event_id"] == claim_id
