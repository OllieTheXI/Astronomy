import json
from pathlib import Path

import pytest

from astrosolver.application import AstroSolverService
from astrosolver.db.setup import connect, initialize
from astrosolver.evaluation import (
    DEFAULT_BENCHMARK,
    EVALUATION_MODES,
    compare_ablations,
    evaluate_benchmark,
)
from astrosolver.ingestion.seed_loader import load_seed_directory

ROOT = Path(__file__).parents[1]


@pytest.fixture
def seeded_connection():
    connection = connect(":memory:")
    initialize(connection)
    report = load_seed_directory(connection, ROOT / "data" / "seed")
    assert not report.rolled_back
    try:
        yield connection
    finally:
        connection.close()


def test_golden_suite_has_expected_coverage_and_deterministic_hashes(
    seeded_connection,
):
    first = evaluate_benchmark(seeded_connection, mode="alias-fuzzy")
    second = evaluate_benchmark(seeded_connection, mode="alias-fuzzy")

    assert first["benchmark_version"] == 1
    assert first["queries"] == second["queries"]
    assert {
        case["category"] for case in json.loads(
            DEFAULT_BENCHMARK.read_text(encoding="utf-8")
        )["queries"]
    } >= {
        "definition",
        "mechanism_hybrid",
        "informal_typo",
        "informal",
        "out_of_scope",
    }
    assert all(len(case["output_sha256"]) == 64 for case in first["queries"])
    assert 0.0 <= first["metrics"]["recall_at_k"] <= 1.0
    assert 0.0 <= first["metrics"]["citation_accuracy"] <= 1.0
    assert 0.0 <= first["metrics"]["abstention_precision"] <= 1.0


def test_ablation_runner_reports_deterministic_modes_and_hashes(
    seeded_connection,
):
    results = compare_ablations(seeded_connection)
    repeated = compare_ablations(seeded_connection)

    assert tuple(results) == EVALUATION_MODES
    assert all(
        result["mode"] == mode
        for mode, result in results.items()
    )
    assert all(
        [
            case["output_sha256"] for case in results[mode]["queries"]
        ]
        == [
            case["output_sha256"] for case in repeated[mode]["queries"]
        ]
        for mode in EVALUATION_MODES
    )


def test_golden_suite_recalls_typos_and_abstains_on_unsupported_details(
    seeded_connection,
):
    report = evaluate_benchmark(seeded_connection, mode="alias-fuzzy")
    cases = {case["id"]: case for case in report["queries"]}

    assert "leavitt-1912" in cases["cepheid-informal-typo"]["recalled_source_keys"]
    assert cases["black-hole-sound-trap"]["abstained"] is True
    assert report["metrics"]["predicted_abstentions"] == 1
    assert report["metrics"]["expected_abstentions"] == 1
    assert report["metrics"]["abstention_precision"] == 1.0
    assert report["metrics"]["citation_accuracy"] == 1.0


def test_ablation_suite_separates_fuzzy_and_alias_only_queries(seeded_connection):
    results = compare_ablations(seeded_connection)
    cases_by_mode = {
        mode: {
            case["id"]: case
            for case in report["queries"]
        }
        for mode, report in results.items()
    }

    lexical = cases_by_mode["lexical-only"]
    fuzzy = cases_by_mode["alias-fuzzy"]
    graph = cases_by_mode["graph-boosted"]
    assert lexical["cepheid-strict-fuzzy"]["recalled_source_keys"] == []
    assert "leavitt-1912" in fuzzy["cepheid-strict-fuzzy"]["recalled_source_keys"]
    assert "leavitt-1912" in graph["cepheid-strict-fuzzy"]["recalled_source_keys"]
    assert lexical["hr-abbreviation-alias"]["recalled_source_keys"] == []
    assert "openstax-hr-diagram" in fuzzy["hr-abbreviation-alias"]["recalled_source_keys"]
    assert "openstax-hr-diagram" in graph["hr-abbreviation-alias"]["recalled_source_keys"]
    assert results["lexical-only"]["metrics"]["recall_at_k"] == pytest.approx(
        5 / 7
    )
    assert results["alias-fuzzy"]["metrics"]["recall_at_k"] == 1.0
    assert results["graph-boosted"]["metrics"]["recall_at_k"] == 1.0


def test_abstention_fallback_deconstructs_and_returns_one_hop_pivots(
    seeded_connection,
):
    source_id = seeded_connection.execute(
        "SELECT source_id FROM sources ORDER BY source_id LIMIT 1"
    ).fetchone()[0]
    source_concept_id = seeded_connection.execute(
        "SELECT concept_id FROM concepts WHERE name = ?",
        ("Stellar parallax",),
    ).fetchone()[0]
    adjacent_concept_id = seeded_connection.execute(
        "SELECT concept_id FROM concepts WHERE name = ?",
        ("Galaxy distance",),
    ).fetchone()[0]
    seeded_connection.execute(
        """
        INSERT INTO concept_relationships (
            concept_id, related_concept_id, relationship_type, source_id,
            description
        ) VALUES (?, ?, ?, ?, ?)
        """,
        (
            source_concept_id,
            adjacent_concept_id,
            "estimates",
            source_id,
            "Synthetic one-hop pivot for the fallback test.",
        ),
    )

    response = AstroSolverService(seeded_connection).answer(
        "Why does stellar parallax make quasars blue, noisy, and imaginary?"
    )

    assert response.status == "abstain"
    context = response.abstention_context
    assert context is not None
    assert context.reason == "out_of_scope"
    assert "Stellar parallax" in context.recognized_pieces
    assert {"quasar", "blue", "noisy", "imaginary"} <= set(
        context.missing_pieces
    )
    assert "Galaxy distance" in context.graph_pivots
    assert len(context.graph_pivots) <= 5
    placeholders = ",".join("?" for _ in context.recognized_pieces)
    recognized_ids = tuple(
        row[0]
        for row in seeded_connection.execute(
            "SELECT concept_id FROM concepts "
            f"WHERE name IN ({placeholders})",
            context.recognized_pieces,
        )
    )
    placeholders = ",".join("?" for _ in recognized_ids)
    one_hop_names = {
        row[0]
        for row in seeded_connection.execute(
            f"""
            SELECT source.name
            FROM concept_relationships AS edges
            JOIN concepts AS source
              ON source.concept_id = edges.concept_id
            WHERE edges.related_concept_id IN ({placeholders})
            UNION
            SELECT target.name
            FROM concept_relationships AS edges
            JOIN concepts AS target
              ON target.concept_id = edges.related_concept_id
            WHERE edges.concept_id IN ({placeholders})
            """,
            (*recognized_ids, *recognized_ids),
        )
    }
    assert set(context.graph_pivots) <= one_hop_names


def test_abstention_fallback_hands_off_descriptive_free_fall_query(
    seeded_connection,
):
    response = AstroSolverService(seeded_connection).answer(
        "Explain free-fall time for quasars that are blue, noisy, and imaginary."
    )

    assert response.status == "abstain"
    assert response.abstention_context is not None
    assert response.abstention_context.solver_handoff is not None
    assert response.abstention_context.solver_handoff.name == (
        "Uniform-sphere free-fall time"
    )
    assert response.solver_suggestion is not None
    assert response.solver_suggestion.equation_id == (
        response.abstention_context.solver_handoff.id
    )


def test_evaluation_includes_structured_context_for_out_of_scope_abstention(
    seeded_connection,
):
    report = evaluate_benchmark(seeded_connection, mode="alias-fuzzy")
    case = next(
        item
        for item in report["queries"]
        if item["id"] == "black-hole-sound-trap"
    )

    assert case["abstained"] is True
    assert set(case["abstention_context"]) == {
        "reason",
        "recognized_pieces",
        "missing_pieces",
        "graph_pivots",
        "solver_handoff",
    }


def test_abstention_precision_is_zero_when_no_abstention_was_predicted(
    seeded_connection,
    tmp_path,
):
    benchmark = json.loads(
        DEFAULT_BENCHMARK.read_text(encoding="utf-8")
    )
    benchmark["queries"] = benchmark["queries"][:1]
    benchmark_path = tmp_path / "single-query.json"
    benchmark_path.write_text(json.dumps(benchmark), encoding="utf-8")

    report = evaluate_benchmark(
        seeded_connection,
        benchmark_path,
        mode="lexical-only",
    )

    assert report["metrics"]["predicted_abstentions"] == 0
    assert report["metrics"]["abstention_precision"] == 0.0
