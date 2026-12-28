import json
import math
import sqlite3

import pytest

from astrosolver.cli import main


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
        ]
    ) == 0

    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "knowledge"
    assert "149,597,870.7 km" in result["answer"]
    assert result["verification_status"] == "verified"
    assert result["sources"][0]["citation"].startswith("IAU 2012 Resolution B2")
    assert "knowledge" not in result
    assert "parsed_question" not in result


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
    assert len(registered["registered"]) == 4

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
