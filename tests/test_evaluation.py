import json
from pathlib import Path

import pytest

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


def test_ablation_runner_reports_all_deterministic_modes(seeded_connection):
    results = compare_ablations(seeded_connection)

    assert tuple(results) == EVALUATION_MODES
    assert all(
        result["mode"] == mode
        for mode, result in results.items()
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
