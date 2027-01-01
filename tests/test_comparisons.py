import json
import sqlite3
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from astrosolver.application import AstroSolverService
from astrosolver.application.service import (
    execute_fact_lookup,
    generate_comparison_matrix,
)
from astrosolver.cli import main
from astrosolver.db.setup import connect, initialize
from astrosolver.ingestion.json_importer import import_json
from astrosolver.ingestion.seed_loader import load_seed_directory
from astrosolver.math_engine import unit_engine
from astrosolver.parser import FactLookupIntent

SEED_DIRECTORY = Path(__file__).parents[1] / "data" / "seed"


def test_fact_lookup_returns_value_with_units_and_citation():
    repo = Mock()
    obj = SimpleNamespace(
        object_id=1,
        primary_name="M31",
        object_type="galaxy",
        description="A nearby galaxy.",
    )
    measurement = SimpleNamespace(
        property_name="distance",
        value="2.50",
        unit="Mpc",
        uncertainty="0.05",
        uncertainty_plus="0.07",
        uncertainty_minus="0.04",
        measurement_method="Cepheid Variable",
        band="V",
        epoch="J2000",
        verification_status="verified",
        source_id=12,
    )
    repo.find_objects_by_name.return_value = [obj]
    repo.get_object_measurements.return_value = [measurement]
    repo.get_source.return_value = SimpleNamespace(
        citation="Example primary reference"
    )

    answer = execute_fact_lookup(
        FactLookupIntent(["M31"], "distance", False),
        repo,
    )

    assert answer == (
        "M31 distance: 2.50 +0.07/-0.04 Mpc "
        "(method: Cepheid Variable; band: V; epoch: J2000; "
        "verification: verified) | Example primary reference"
    )


def test_fact_lookup_reports_missing_data_without_guessing():
    repo = Mock()
    repo.find_objects_by_name.return_value = [
        SimpleNamespace(
            object_id=2,
            primary_name="M82",
            object_type="galaxy",
            description=None,
        )
    ]
    repo.get_object_measurements.return_value = []

    answer = execute_fact_lookup(
        FactLookupIntent(["M82"], "mass", False),
        repo,
    )

    assert answer == "No verifiable data for mass for M82."


def test_generate_comparison_matrix_aligns_units():
    objects = [
        SimpleNamespace(
            primary_name="Object A",
            measurements=[
                {
                    "property_name": "distance",
                    "value": "2",
                    "unit": "Mpc",
                    "source_citation": "Source A",
                }
            ],
        ),
        SimpleNamespace(
            primary_name="Object B",
            measurements=[
                {
                    "property_name": "distance",
                    "value": "1500",
                    "unit": "kpc",
                    "source_citation": "Source B",
                }
            ],
        ),
    ]

    matrix = generate_comparison_matrix(objects, unit_engine)

    assert matrix["Property"] == ["Object A", "Object B"]
    assert matrix["Distance"][0] == "2 Mpc [Source A]"
    assert matrix["Distance"][1] == "1.500 Mpc* [Source B]"


def test_generate_comparison_matrix_handles_asymmetric_missing_properties():
    object_a = SimpleNamespace(
        primary_name="Object A",
        measurements=[
            {
                "property_name": name,
                "value": "1",
                "unit": "dimensionless",
                "source_citation": "Source A",
            }
            for name in ("distance", "mass", "age", "redshift", "luminosity")
        ],
    )
    object_b = SimpleNamespace(
        primary_name="Object B",
        measurements=[
            {
                "property_name": name,
                "value": "2",
                "unit": "dimensionless",
                "source_citation": "Source B",
            }
            for name in ("distance", "mass")
        ],
    )

    matrix = generate_comparison_matrix([object_a, object_b], unit_engine)

    assert len(matrix) == 6
    assert all(len(values) == 2 for values in matrix.values())
    assert matrix["Age"][1] == "N/A"
    assert matrix["Redshift"][1] == "N/A"


def test_measurement_import_accepts_portable_source_id_and_optional_fields():
    connection = connect(":memory:")
    initialize(connection)
    payload = {
        "sources": [{"citation": "Example source"}],
        "astronomical_objects": [
            {"primary_name": "M31", "object_type": "galaxy"},
            {"primary_name": "M82", "object_type": "galaxy"},
        ],
        "object_measurements": [
            {
                "object_name": "M31",
                "property_name": "distance",
                "value": "2.50",
                "unit": "Mpc",
                "source_id": "Example source",
                "uncertainty_plus": "0.07",
                "uncertainty_minus": "0.04",
                "method": "Cepheid Variable",
                "band": "V",
                "epoch": "J2000",
            },
            {
                "object_name": "M82",
                "property_name": "distance",
                "value": "3.60",
                "unit": "Mpc",
                "source_id": "Example source",
            },
        ],
    }

    report = import_json(connection, json.dumps(payload))
    assert not report.rolled_back
    assert not report.invalid_records
    m31 = connection.execute(
        """
        SELECT uncertainty_plus, uncertainty_minus, measurement_method,
               band, epoch
        FROM object_measurements
        JOIN astronomical_objects USING (object_id)
        WHERE primary_name = ?
        """,
        ("M31",),
    ).fetchone()
    m82 = connection.execute(
        """
        SELECT uncertainty_plus, uncertainty_minus, measurement_method,
               band, epoch
        FROM object_measurements
        JOIN astronomical_objects USING (object_id)
        WHERE primary_name = ?
        """,
        ("M82",),
    ).fetchone()
    assert m31 == ("0.07", "0.04", "Cepheid Variable", "V", "J2000")
    assert m82 == (None, None, None, None, None)
    connection.close()


def test_v5_migration_adds_measurement_metadata_without_losing_values():
    connection = sqlite3.connect(":memory:")
    connection.execute(
        """
        CREATE TABLE object_measurements (
            measurement_id INTEGER PRIMARY KEY,
            value TEXT NOT NULL
        )
        """
    )
    connection.execute(
        "INSERT INTO object_measurements (value) VALUES (?)",
        ("1.2300",),
    )
    connection.commit()
    connection.execute("PRAGMA user_version = 5")
    connection.commit()

    initialize(connection)

    columns = {
        row[1]
        for row in connection.execute("PRAGMA table_info(object_measurements)")
    }
    value = connection.execute(
        "SELECT value FROM object_measurements WHERE measurement_id = ?",
        (1,),
    ).fetchone()[0]
    assert {
        "uncertainty_plus",
        "uncertainty_minus",
        "band",
        "epoch",
    }.issubset(columns)
    assert value == "1.2300"
    assert connection.execute("PRAGMA user_version").fetchone()[0] == 6
    connection.close()


def test_cli_runs_fact_lookup_and_comparison_end_to_end(tmp_path, capsys):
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
            "of",
            "Andromeda",
            "Galaxy?",
            "--json",
        ]
    ) == 0
    fact = json.loads(capsys.readouterr().out)
    assert fact["status"] == "fact_lookup"
    assert "2.5e6 light_year" in fact["answer"]
    assert "NASA Hubble Messier Catalog: Messier 31" in fact["answer"]

    assert main(
        [
            "--database",
            str(database),
            "ask",
            "Compare",
            "the",
            "distance",
            "of",
            "Andromeda",
            "Galaxy",
            "vs",
            "M82",
        ]
    ) == 0
    comparison = capsys.readouterr().out
    assert "Source-backed comparison notes:" in comparison
    assert "Andromeda Galaxy" in comparison
    assert "M82" in comparison
    assert "2.5e6" in comparison
    assert "12e6" in comparison
    assert "NASA Hubble Messier Catalog:" in comparison
    assert "Messier 31" in comparison


def test_explicit_calculation_inputs_are_not_replaced_by_fact_lookup():
    with closing(connect(":memory:")) as connection:
        initialize(connection)
        report = load_seed_directory(connection, SEED_DIRECTORY)
        assert not report.rolled_back and not report.invalid_records
        equation_id = connection.execute(
            "SELECT equation_id FROM equations WHERE name = ?",
            ("Distance modulus",),
        ).fetchone()[0]

        response = AstroSolverService(connection).answer(
            "Calculate the distance of Andromeda Galaxy from apparent and "
            "absolute magnitude.",
            known_values={
                "m": ("8", "dimensionless"),
                "M": ("3", "dimensionless"),
            },
            target_variable="d",
            equation_id=equation_id,
        )

        assert response.status == "calculated"
        assert response.calculation is not None
