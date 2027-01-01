import json
import math
from pathlib import Path
import sqlite3

import pytest

from astrosolver.cli import main
from astrosolver.curation import CurationJournal


def test_cli_initializes_and_loads_seed_data(tmp_path, capsys):
    database = tmp_path / "astrosolver.db"
    assert main(["--database", str(database), "init"]) == 0
    initialized = json.loads(capsys.readouterr().out)
    assert initialized["status"] == "initialized"

    assert main(["--database", str(database), "seed"]) == 0
    loaded = json.loads(capsys.readouterr().out)
    assert loaded["inserted"]["equations"] == 19
    assert loaded["inserted"]["constants"] == 10


def test_cli_returns_structured_explanation_and_calculation(tmp_path, capsys):
    database = tmp_path / "astrosolver.db"
    main(["--database", str(database), "seed"])
    capsys.readouterr()

    assert main(
        [
            "--database",
            str(database),
            "ask",
            "What",
            "is",
            "the",
            "distance",
            "modulus?",
            "--verbose",
        ]
    ) == 0
    explanation = json.loads(capsys.readouterr().out)
    assert explanation["status"] == "knowledge"
    assert explanation["knowledge"]["equations"][0]["name"] == "Distance modulus"

    assert main(
        [
            "--database",
            str(database),
            "ask",
            "Calculate",
            "the",
            "distance",
            "from",
            "apparent",
            "and",
            "absolute",
            "magnitude.",
            "--values",
            (
                '{"m":{"value":"8","unit":"dimensionless"},'
                '"M":{"value":"3","unit":"dimensionless"}}'
            ),
            "--verbose",
        ]
    ) == 0
    calculation = json.loads(capsys.readouterr().out)
    assert calculation["status"] == "calculated"
    assert calculation["calculation"]["target_symbol"] == "d"


def test_cli_answers_earth_sun_distance_concisely(tmp_path, capsys):
    database = tmp_path / "astrosolver.db"
    assert main(["--database", str(database), "seed"]) == 0
    capsys.readouterr()

    assert main(
        [
            "--database",
            str(database),
            "ask",
            "What",
            "is",
            "the",
            "distance",
            "from",
            "Earth",
            "to",
            "the",
            "Sun?",
            "--json",
        ]
    ) == 0

    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "knowledge"
    assert "149,597,870.7 km" in result["answer"]
    assert result["verification_status"] == "verified"
    assert result["sources"][0]["citation"].startswith("IAU 2012 Resolution B2")
    assert "knowledge" not in result
    assert "parsed_question" not in result


def test_cli_returns_cited_qualitative_answer_concisely(tmp_path, capsys):
    database = tmp_path / "astrosolver.db"
    assert main(["--database", str(database), "seed"]) == 0
    capsys.readouterr()

    assert main(
        [
            "--database",
            str(database),
            "ask",
            "Why is a starburst galaxy an intense episode of star formation?",
            "--json",
        ]
    ) == 0

    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "knowledge"
    assert "Source-backed explanation:" in result["answer"]
    assert "NASA Hubble Messier Catalog: Messier 82" in result["answer"]
    assert "knowledge" not in result


def test_cli_returns_structured_abstention_context(tmp_path, capsys):
    database = tmp_path / "abstention.db"
    assert main(["--database", str(database), "seed"]) == 0
    capsys.readouterr()

    assert main(
        [
            "--database",
            str(database),
            "ask",
            "What color is the sound inside a black hole?",
            "--json",
        ]
    ) == 0

    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "abstain"
    context = result["abstention_context"]
    assert context["reason"] == "out_of_scope"
    assert context["recognized_pieces"] == ["Black hole"]
    assert {"color", "sound"} <= set(context["missing_pieces"])
    assert context["solver_handoff"] is None


def test_cli_curation_workflow_approves_local_knowledge_and_reviews_gaps(
    tmp_path,
    capsys,
):
    database = tmp_path / "curation.db"
    assert main(["--database", str(database), "seed"]) == 0
    capsys.readouterr()

    assert main(
        [
            "--database",
            str(database),
            "approve-alias",
            "--concept",
            "Stellar parallax",
            "--term",
            "geometric parallax lookup",
        ]
    ) == 0
    capsys.readouterr()
    assert main(
        [
            "--database",
            str(database),
            "approve-claim",
            "--concept",
            "Stellar parallax",
            "--claim",
            "A parallax observation supports a geometric distance estimate.",
            "--source-citation",
            "OpenStax, Astronomy 2e, Section 19.2: Surveying the Stars",
            "--section",
            "Parallax",
        ]
    ) == 0
    assert json.loads(capsys.readouterr().out)["verification_status"] == (
        "unverified"
    )
    assert main(
        [
            "--database",
            str(database),
            "approve-edge",
            "--concept",
            "Stellar parallax",
            "--related-concept",
            "Galaxy distance",
            "--relationship",
            "estimates",
            "--source-citation",
            "OpenStax, Astronomy 2e, Section 19.2: Surveying the Stars",
        ]
    ) == 0
    capsys.readouterr()

    assert main(
        [
            "--database",
            str(database),
            "ask",
            "Explain",
            "stellar",
            "parallax.",
            "--json",
        ]
    ) == 0
    answer = json.loads(capsys.readouterr().out)["answer"]
    assert "Human-approved claim" in answer
    assert "estimates" in answer

    assert main(
        [
            "--database",
            str(database),
            "ask",
            "Why",
            "are",
            "quasars",
            "blue?",
        ]
    ) == 0
    capsys.readouterr()
    assert main(["--database", str(database), "gaps"]) == 0
    gaps = json.loads(capsys.readouterr().out)["unanswered_questions"]
    assert gaps and gaps[0]["query"] == "Why are quasars blue?"
    assert main(
        [
            "--database",
            str(database),
            "resolve-gap",
            "Why",
            "are",
            "quasars",
            "blue?",
            "--note",
            "Added a source review task.",
        ]
    ) == 0
    capsys.readouterr()
    assert main(["--database", str(database), "gaps"]) == 0
    assert json.loads(capsys.readouterr().out)["unanswered_questions"] == []


def test_cli_default_ask_output_is_human_readable(tmp_path, capsys):
    database = tmp_path / "readable.db"
    assert main(["--database", str(database), "seed"]) == 0
    capsys.readouterr()

    assert main(
        [
            "--database",
            str(database),
            "ask",
            "Explain",
            "Wien",
            "wavelength",
            "displacement",
            "law.",
        ]
    ) == 0

    output = capsys.readouterr().out
    assert "This looks like a calculation for the" in output
    assert "λ_peak" in output
    assert "Where" in output
    assert "partially_verified" not in output
    assert '"solver_suggestion"' not in output

    assert main(
        [
            "--database",
            str(database),
            "ask",
            "What",
            "is",
            "the",
            "distance",
            "of",
            "Andromeda",
            "Galaxy?",
        ]
    ) == 0
    fact_output = capsys.readouterr().out
    assert not fact_output.lstrip().startswith("{")
    assert "verification:" not in fact_output.casefold()
    assert "partially_verified" not in fact_output


def test_cli_records_query_specific_relevance_feedback(tmp_path, capsys):
    database = tmp_path / "feedback.db"
    assert main(["--database", str(database), "seed"]) == 0
    capsys.readouterr()

    assert main(
        [
            "--database",
            str(database),
            "feedback",
            "Explain",
            "stellar",
            "parallax.",
            "--entity-type",
            "concept",
            "--entity-name",
            "Stellar parallax",
            "--relevant",
        ]
    ) == 0
    assert json.loads(capsys.readouterr().out)["status"] == (
        "feedback_recorded"
    )

    journal = CurationJournal(database.with_name("feedback.db.curation.jsonl"))
    assert journal.feedback_adjustment(
        "Explain stellar parallax.",
        "concept",
        "Stellar parallax",
    ) == 1.0


def test_cli_runs_golden_benchmark_and_ablation_modes(tmp_path, capsys):
    database = tmp_path / "evaluation.db"
    assert main(["--database", str(database), "seed"]) == 0
    capsys.readouterr()

    assert main(
        ["--database", str(database), "evaluate", "--mode", "alias-fuzzy"]
    ) == 0
    standard = json.loads(capsys.readouterr().out)
    assert standard["mode"] == "alias-fuzzy"
    assert {
        "recall_at_k",
        "citation_accuracy",
        "abstention_precision",
        "intent_accuracy",
    } <= standard["metrics"].keys()

    assert main(
        ["--database", str(database), "evaluate", "--ablation"]
    ) == 0
    ablations = json.loads(capsys.readouterr().out)
    assert set(ablations) == {
        "lexical-only",
        "alias-fuzzy",
        "graph-boosted",
    }


def test_cli_runs_standalone_integrity_audit(tmp_path, capsys):
    database = tmp_path / "audit.db"
    assert main(["--database", str(database), "init"]) == 0
    capsys.readouterr()

    assert main(["--database", str(database), "audit"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "ok"
    assert report["finding_counts"]["error"] == 0


def test_cli_undoes_a_created_alias_and_keeps_audit_history(
    tmp_path,
    capsys,
):
    database = tmp_path / "undo.db"
    assert main(["--database", str(database), "seed"]) == 0
    capsys.readouterr()
    assert main(
        [
            "--database",
            str(database),
            "approve-alias",
            "--concept",
            "Stellar parallax",
            "--term",
            "synthetic accepted alias",
        ]
    ) == 0
    approved = json.loads(capsys.readouterr().out)

    assert main(
        [
            "--database",
            str(database),
            "undo-curation",
            approved["event_id"],
            "--note",
            "Undo the test alias.",
        ]
    ) == 0
    undone = json.loads(capsys.readouterr().out)
    assert undone["target_event_id"] == approved["event_id"]

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM synonyms WHERE term = ?",
            ("synthetic accepted alias",),
        ).fetchone() == (0,)

    assert main(["--database", str(database), "curation-log"]) == 0
    events = json.loads(capsys.readouterr().out)["events"]
    assert [event["event"] for event in events[-2:]] == [
        "approved_curation",
        "undo",
    ]


def test_cli_recovers_alias_undo_after_database_delete_failure(
    tmp_path,
    capsys,
):
    database = tmp_path / "undo-recovery.db"
    assert main(["--database", str(database), "seed"]) == 0
    capsys.readouterr()
    assert main(
        [
            "--database",
            str(database),
            "approve-alias",
            "--concept",
            "Stellar parallax",
            "--term",
            "recovery alias",
        ]
    ) == 0
    approved = json.loads(capsys.readouterr().out)
    with sqlite3.connect(database) as connection:
        connection.execute(
            """
            CREATE TRIGGER block_alias_undo
            BEFORE DELETE ON synonyms
            WHEN OLD.term = 'recovery alias'
            BEGIN
                SELECT RAISE(ABORT, 'simulated delete failure');
            END
            """
        )

    with pytest.raises(sqlite3.IntegrityError):
        main(
            [
                "--database",
                str(database),
                "undo-curation",
                approved["event_id"],
                "--note",
                "Exercise recovery.",
            ]
        )

    with sqlite3.connect(database) as connection:
        connection.execute("DROP TRIGGER block_alias_undo")
    assert main(["--database", str(database), "curation-log"]) == 0
    events = json.loads(capsys.readouterr().out)["events"]

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM synonyms WHERE term = ?",
            ("recovery alias",),
        ).fetchone() == (0,)
    assert [event["event"] for event in events[-2:]] == [
        "approved_curation",
        "undo",
    ]


def test_cli_rejects_and_undoes_associative_and_taxonomy_edges(
    tmp_path,
    capsys,
):
    database = tmp_path / "edge-curation.db"
    citation = "OpenStax, Astronomy 2e, Section 19.2: Surveying the Stars"
    assert main(["--database", str(database), "seed"]) == 0
    capsys.readouterr()

    approval_ids = []
    for relationship in ("synthetic_association", "is-a"):
        assert main(
            [
                "--database",
                str(database),
                "approve-edge",
                "--concept",
                "Stellar parallax",
                "--related-concept",
                "Galaxy distance",
                "--relationship",
                relationship,
                "--source-citation",
                citation,
            ]
        ) == 0
        approval = json.loads(capsys.readouterr().out)
        approval_ids.append(approval["event_id"])
        with sqlite3.connect(database) as connection:
            assert connection.execute(
                """
                SELECT COUNT(*) FROM concept_relationships
                WHERE relationship_type = ?
                """,
                (relationship,),
            ).fetchone() == (1,)

        assert main(
            [
                "--database",
                str(database),
                "undo-curation",
                approval["event_id"],
                "--note",
                "Remove this test relationship.",
            ]
        ) == 0
        capsys.readouterr()
        with sqlite3.connect(database) as connection:
            assert connection.execute(
                """
                SELECT COUNT(*) FROM concept_relationships
                WHERE relationship_type = ?
                """,
                (relationship,),
            ).fetchone() == (0,)

    rejection_ids = []
    for relationship in (
        "synthetic_rejected_relation",
        "is-a",
    ):
        assert main(
            [
                "--database",
                str(database),
                "reject-edge",
                "--concept",
                "Stellar parallax",
                "--related-concept",
                "Galaxy distance",
                "--relationship",
                relationship,
                "--source-citation",
                citation,
                "--note",
                "The cited source does not establish this edge.",
            ]
        ) == 0
        rejected = json.loads(capsys.readouterr().out)
        assert rejected["status"] == "edge_rejected"
        rejection_ids.append(rejected["event_id"])
        assert main(
            [
                "--database",
                str(database),
                "undo-curation",
                rejected["event_id"],
                "--note",
                "Reopen the rejected edge for review.",
            ]
        ) == 0
        capsys.readouterr()

    journal = CurationJournal(
        database.with_name("edge-curation.db.curation.jsonl")
    )
    events = journal.audit_events()
    assert [event["action"] for event in events if event["event"] == "approved_curation"] == [
        "edge",
        "edge",
    ]
    assert sum(event["event"] == "rejected_edge" for event in events) == 2
    assert sum(event["event"] == "undo" for event in events) == 4
    assert all(
        event["target_event_id"] in {*approval_ids, *rejection_ids}
        for event in events
        if event["event"] == "undo"
    )


def test_cli_surfaces_ambiguous_values_json(tmp_path):
    try:
        main(
            [
                "--database",
                str(tmp_path / "astrosolver.db"),
                "ask",
                "Calculate",
                "distance",
                "--values",
                "not-json",
            ]
        )
    except SystemExit as error:
        assert error.code == 2
    else:
        raise AssertionError("invalid JSON should be rejected by argparse")


def test_cli_plots_hr_data_without_overwriting_existing_output(tmp_path, capsys):
    source = tmp_path / "hr.csv"
    source.write_text(
        "temperature,luminosity\n6000,0.1\n10000,10\n",
        encoding="utf-8",
    )
    output = tmp_path / "hr.svg"
    args = [
        "hr-plot",
        str(source),
        "--x-column",
        "temperature",
        "--y-column",
        "luminosity",
        "--x-unit",
        "kelvin",
        "--y-unit",
        "solar_luminosity",
        "--source",
        "Example table 1",
        "--output",
        str(output),
    ]
    assert main(args) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "rendered"
    assert result["points"] == 2
    assert "<svg" in output.read_text(encoding="utf-8")

    try:
        main(args)
    except SystemExit as error:
        assert error.code == 2
    else:
        raise AssertionError("existing SVG output must not be overwritten")


def test_cli_runs_period_estimation_from_csv(tmp_path, capsys):
    source = tmp_path / "light-curve.csv"
    rows = ["time,flux"]
    rows.extend(
        f"{index},{math.sin(2 * math.pi * index / 10)}"
        for index in range(100)
    )
    source.write_text("\n".join(rows), encoding="utf-8")
    assert main(
        [
            "period",
            str(source),
            "--x-column",
            "time",
            "--y-column",
            "flux",
            "--x-unit",
            "day",
            "--y-unit",
            "dimensionless",
            "--source",
            "Synthetic test data",
            "--minimum-frequency",
            "0.05",
            "--maximum-frequency",
            "0.2",
            "--frequency-count",
            "301",
        ]
    ) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["period"] == 10.0
    assert result["period_unit"] == "day"


def test_cli_registers_portable_sources_and_gates_unverified_calculations(
    tmp_path,
    capsys,
):
    database = tmp_path / "astrosolver.db"
    assert main(["--database", str(database), "seed"]) == 0
    capsys.readouterr()

    assert main(
        [
            "--database",
            str(database),
            "register-sources",
            "data/sources/manifest.json",
        ]
    ) == 0
    registered = json.loads(capsys.readouterr().out)
    expected_count = len(
        json.loads(
            (Path(__file__).parents[1] / "data" / "sources" / "manifest.json")
            .read_text(encoding="utf-8")
        )["documents"]
    )
    assert len(registered["registered"]) == expected_count
    assert len(registered["metadata_only"]) == expected_count

    with sqlite3.connect(database) as connection:
        equation_id = connection.execute(
            "SELECT equation_id FROM equations WHERE name = ?",
            ("Inverse-square luminosity and flux",),
        ).fetchone()[0]

    args = [
        "--database",
        str(database),
        "ask",
        "Calculate",
        "flux",
        "from",
        "luminosity",
        "and",
        "distance.",
        "--equation-id",
        str(equation_id),
        "--target",
        "F",
        "--values",
        '{"L":{"value":"100","unit":"watt"},"d":{"value":"2","unit":"meter"}}',
        "--verbose",
    ]
    with pytest.raises(ValueError, match="is unverified"):
        main(args)

    assert main([*args, "--allow-unverified"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["calculation"]["verification_status"] == "unverified"
    assert any(
        "experimental use" in warning
        for warning in result["calculation"]["warnings"]
    )
