import json

import pytest

from astrosolver.db.repository import Repository
from astrosolver.db.object_repository import ObjectRepository
from astrosolver.db.setup import connect, initialize
from astrosolver.ingestion.csv_importer import import_csv
from astrosolver.ingestion.exporter import export_csv, export_json
from astrosolver.ingestion.json_importer import import_json
from astrosolver.ingestion.seed_loader import load_seed_directory
from astrosolver.validation.decimal_validator import validate_decimal
from astrosolver.validation.equation_validator import validate_expression
from astrosolver.validation.record_validator import validate_record
from astrosolver.validation.unit_validator import validate_unit


@pytest.fixture
def connection():
    database = connect(":memory:")
    initialize(database)
    try:
        yield database
    finally:
        database.close()


def test_decimal_and_unit_validation_preserve_exact_input():
    assert validate_decimal("1.230000", "value") == "1.230000"
    assert validate_decimal("-0", "uncertainty", nonnegative=True) == "-0"
    assert validate_unit("watt / (meter**2 * kelvin**4)") == (
        "watt / (meter**2 * kelvin**4)"
    )
    assert validate_unit("solar_luminosity") == "solar_luminosity"
    with pytest.raises(ValueError, match="finite"):
        validate_decimal("NaN", "value")
    with pytest.raises(ValueError, match="non-negative"):
        validate_decimal("-0.01", "uncertainty", nonnegative=True)
    with pytest.raises(ValueError, match="valid Pint unit"):
        validate_unit("not_a_real_scientific_unit")


def test_equation_expression_validation_accepts_safe_math_and_rejects_code():
    assert validate_expression("sqrt(x**2) + pi", {"x"}) == "sqrt(x**2) + pi"
    for expression in (
        "x + unknown",
        "__import__('os')",
        "x.real",
        "lambda x: x",
        "x +",
    ):
        with pytest.raises(ValueError):
            validate_expression(expression, {"x"})


def test_record_validation_checks_columns_decimal_values_and_expression(connection):
    invalid = validate_record(
        connection,
        "constants",
        {
            "concept_id": 1,
            "primary_source_id": 1,
            "name": "invalid",
            "symbol": "c",
            "value": "not decimal",
            "unit": "dimensionless",
            "extra": "not a column",
        },
    )
    assert any("valid decimal" in message for message in invalid)
    assert any("unknown field" in message for message in invalid)

    equation_errors = validate_record(
        connection,
        "equations",
        {
            "concept_id": 1,
            "primary_source_id": 1,
            "name": "bad equation",
            "formula": "x = y",
            "expression": "x + y",
            "variables": [{"symbol": "x", "name": "x variable"}],
        },
    )
    assert any("unknown symbol 'y'" in message for message in equation_errors)


def test_json_import_resolves_references_and_is_idempotent(connection):
    payload = {
        "sources": [{"citation": "Seed source"}],
        "concepts": [
            {"name": "Seed concept", "source_citation": "Seed source"}
        ],
        "equations": [
            {
                "concept_name": "Seed concept",
                "primary_source_citation": "Seed source",
                "name": "Test expression",
                "formula": "z = x + 1",
                "expression": "x + 1",
                "variables": [
                    {"symbol": "x", "name": "input", "unit": "meter"},
                    {"symbol": "z", "name": "output", "unit": "meter"},
                ],
            }
        ],
    }
    report = import_json(connection, json.dumps(payload))
    assert report.inserted == {"sources": 1, "concepts": 1, "equations": 1, "variables": 2}
    assert not report.invalid_records
    assert not report.rolled_back

    repository = Repository(connection)
    constant = repository.create_constant(
        1,
        1,
        "precision test",
        "precise_value",
        "1.230000",
        "dimensionless",
    )
    exported = export_json(connection, ("constants",))
    assert json.loads(exported)["constants"][0]["value"] == "1.230000"
    assert constant.value == "1.230000"

    repeat = import_json(connection, json.dumps(payload))
    assert repeat.inserted == {}
    assert len(repeat.skipped_duplicates) == 3
    assert not repeat.rolled_back
    assert connection.execute("SELECT COUNT(*) FROM variables").fetchone() == (2,)


def test_json_import_rolls_back_invalid_batches_and_conflicts(connection):
    report = import_json(
        connection,
        {
            "sources": [{"citation": "Must rollback"}],
            "concepts": [{"name": "invalid", "source_id": 999}],
        },
    )
    assert report.rolled_back
    assert report.invalid_records
    assert connection.execute("SELECT COUNT(*) FROM sources").fetchone() == (0,)

    original = import_json(
        connection,
        {"sources": [{"citation": "Existing", "url": "https://example.invalid"}]},
    )
    assert original.inserted == {"sources": 1}
    conflict = import_json(
        connection,
        {"sources": [{"citation": "Existing", "url": "https://different.invalid"}]},
    )
    assert conflict.rolled_back
    assert "conflicts" in conflict.invalid_records[0]
    assert connection.execute(
        "SELECT url FROM sources WHERE citation = ?",
        ("Existing",),
    ).fetchone() == ("https://example.invalid",)


def test_json_import_rejects_unknown_symbols_units_and_malformed_json(connection):
    report = import_json(
        connection,
        {
            "sources": [{"citation": "Equation source"}],
            "concepts": [{"name": "Equation concept"}],
            "equations": [
                {
                    "concept_id": 1,
                    "primary_source_id": 1,
                    "name": "Bad equation",
                    "formula": "x = y",
                    "expression": "x + y",
                    "variables": [{"symbol": "x", "name": "x"}],
                }
            ],
        },
    )
    assert report.rolled_back
    assert "unknown symbol" in report.invalid_records[0]
    assert connection.execute("SELECT COUNT(*) FROM sources").fetchone() == (0,)

    malformed = import_json(connection, '{"sources": [}', table=None)
    assert malformed.rolled_back
    assert malformed.invalid_records

    invalid_unit = import_json(
        connection,
        [
            {
                "citation": "Unit source",
                "url": None,
                "doi": None,
                "published_year": None,
            }
        ],
        table="sources",
    )
    assert invalid_unit.inserted == {"sources": 1}

    unit_source = Repository(connection).create_source("Real unit source")
    unit_concept = Repository(connection).create_concept("Real unit concept")
    invalid_constant = import_json(
        connection,
        [
            {
                "concept_id": unit_concept.concept_id,
                "primary_source_id": unit_source.source_id,
                "name": "bad unit",
                "symbol": "bad_unit",
                "value": "1.0",
                "unit": "unknown_unit_xyz",
            }
        ],
        table="constants",
    )
    assert invalid_constant.rolled_back
    assert any("Pint unit" in error for error in invalid_constant.invalid_records)


def test_csv_import_and_export_preserve_strings_and_reject_bad_rows(connection):
    report = import_csv(
        connection,
        "sources",
        "citation,doi,url,published_year\nCSV source,,,2024\n",
    )
    assert report.inserted == {"sources": 1}
    assert "CSV source" in export_csv(connection, "sources")

    exported = export_json(connection, ("sources",))
    other_connection = connect(":memory:")
    initialize(other_connection)
    try:
        round_trip = import_json(
            other_connection,
            export_json(connection, ("sources",)),
        )
        assert round_trip.inserted == {"sources": 1}
    finally:
        other_connection.close()

    invalid_csv = import_csv(
        connection,
        "sources",
        "citation,unexpected\nBad row,extra\n",
    )
    assert invalid_csv.rolled_back
    assert invalid_csv.invalid_records


def test_seed_loader_orders_records_is_idempotent_and_rolls_back(tmp_path, connection):
    seed_directory = tmp_path / "seed"
    seed_directory.mkdir()
    (seed_directory / "sources.json").write_text(
        json.dumps([{"citation": "Seed loader source"}]),
        encoding="utf-8",
    )
    (seed_directory / "concepts.json").write_text(
        json.dumps(
            [{"name": "Seed loader concept", "source_citation": "Seed loader source"}]
        ),
        encoding="utf-8",
    )

    first = load_seed_directory(connection, seed_directory)
    assert first.inserted == {"sources": 1, "concepts": 1}
    second = load_seed_directory(connection, seed_directory)
    assert second.inserted == {}
    assert len(second.skipped_duplicates) == 2

    (seed_directory / "equations.json").write_text(
        json.dumps(
            [
                {
                    "concept_name": "Seed loader concept",
                    "primary_source_citation": "Missing source",
                    "name": "Invalid equation",
                    "formula": "x = 1",
                }
            ]
        ),
        encoding="utf-8",
    )
    failed = load_seed_directory(connection, seed_directory)
    assert failed.rolled_back
    assert failed.invalid_records
    assert connection.execute("SELECT COUNT(*) FROM equations").fetchone() == (0,)


def test_science_seed_loads_distinct_sourced_objects_and_equations(connection):
    report = load_seed_directory(connection, "data/seed")
    assert not report.rolled_back
    assert not report.invalid_records
    assert report.inserted["sources"] == 32
    assert report.inserted["concepts"] == 28
    assert report.inserted["astronomical_objects"] == 19
    assert report.inserted["equations"] == 19
    assert report.inserted["object_sources"] == 32

    required_objects = {
        "Andromeda Galaxy",
        "Sombrero Galaxy",
        "Whirlpool Galaxy",
        "NGC 4536",
        "MCG+07-33-027",
        "NGC 1569",
        "Antennae Galaxies",
        "Arp 143",
        "Arp 147",
        "Cartwheel Galaxy",
        "M82",
        "M82 X-1",
        "M82 X-2",
        "SN 2014J",
        "GW170817",
        "Terzan 5",
    }
    seeded_objects = {
        row[0]
        for row in connection.execute(
            "SELECT primary_name FROM astronomical_objects"
        )
    }
    assert required_objects <= seeded_objects

    guide_citation = (
        "Science Olympiad Division C Astronomy 2027: In-Depth DSO Guide"
    )
    guide_associations = connection.execute(
        "SELECT COUNT(*) FROM object_sources "
        "JOIN sources USING (source_id) WHERE citation = ?",
        (guide_citation,),
    ).fetchone()[0]
    assert guide_associations == 13
    second_load = load_seed_directory(connection, "data/seed")
    assert not second_load.rolled_back
    assert not second_load.invalid_records
    assert not second_load.inserted

    objects = ObjectRepository(connection)
    m82_x1 = objects.find_objects_by_name("M82 X-1")
    m82_x2 = objects.find_objects_by_name("M82 X-2")
    assert len(m82_x1) == 1
    assert len(m82_x2) == 1
    assert m82_x1[0].object_id != m82_x2[0].object_id
    assert m82_x1[0].object_type == "ultraluminous_x_ray_source"
    assert m82_x2[0].subtype == "pulsar"

    source_id = connection.execute(
        "SELECT source_id FROM sources WHERE citation = ?",
        ("NASA: Ultraluminous X-ray Sources in M82 Galaxy",),
    ).fetchone()[0]
    assert connection.execute(
        "SELECT COUNT(*) FROM object_sources WHERE source_id = ?",
        (source_id,),
    ).fetchone() == (2,)
    assert connection.execute(
        "SELECT COUNT(*) FROM object_relationships WHERE relationship_type = ?",
        ("hosts",),
    ).fetchone() == (3,)
    assert connection.execute(
        "SELECT value FROM constants WHERE symbol = ? COLLATE BINARY",
        ("sigma",),
    ).fetchone() == ("5.670374419184429453970996731889230e-8",)
    required_names = {
        "Andromeda Galaxy",
        "Sombrero Galaxy",
        "Whirlpool Galaxy",
        "NGC 4536",
        "MCG+07-33-027",
        "NGC 1569",
        "Antennae Galaxies",
        "Arp 143",
        "Arp 147",
        "Cartwheel Galaxy",
        "M82",
        "M82 X-1",
        "M82 X-2",
        "SN 2014J",
        "GW170817",
        "Terzan 5",
    }
    stored_names = {
        obj.primary_name for obj in objects.list_objects()
    }
    assert required_names <= stored_names
    assert objects.find_objects_by_name("M31")[0].primary_name == (
        "Andromeda Galaxy"
    )
    assert objects.find_objects_by_name("M82 X-1")[0].object_type == (
        "ultraluminous_x_ray_source"
    )
    assert objects.find_objects_by_name("M82 X-2")[0].subtype == "pulsar"
    assert objects.find_objects_by_name("SN 2014J")[0].object_type == (
        "supernova"
    )
    assert objects.find_objects_by_name("GW170817")[0].object_type == (
        "gravitational_wave_event"
    )

