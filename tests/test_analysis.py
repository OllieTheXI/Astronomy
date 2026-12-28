from decimal import Decimal
import math
import re

import pytest

from astrosolver.analysis import (
    estimate_period,
    load_numeric_csv,
    make_dataset,
    make_hr_diagram,
    render_svg,
)


def test_csv_loader_preserves_decimal_precision_and_requires_source(tmp_path):
    source = tmp_path / "measurements.csv"
    source.write_text("time,flux\n0.00,1.2300\n1.00,2.3400\n", encoding="utf-8")
    dataset = load_numeric_csv(
        source,
        x_column="time",
        y_column="flux",
        x_unit="day",
        y_unit="dimensionless",
        source_citation="Example dataset, Table 1",
    )
    assert dataset.points[0].x == Decimal("0.00")
    assert dataset.points[0].y == Decimal("1.2300")
    assert dataset.source_citation == "Example dataset, Table 1"

    with pytest.raises(ValueError, match="missing required columns"):
        load_numeric_csv(
            source,
            x_column="epoch",
            y_column="flux",
            x_unit="day",
            y_unit="dimensionless",
            source_citation="Example source",
        )


def test_csv_loader_rejects_bad_rows_and_duplicate_headers(tmp_path):
    bad_values = tmp_path / "bad-values.csv"
    bad_values.write_text("time,flux\n0,1\n1,NaN\n", encoding="utf-8")
    with pytest.raises(ValueError, match="finite"):
        load_numeric_csv(
            bad_values,
            x_column="time",
            y_column="flux",
            x_unit="day",
            y_unit="dimensionless",
            source_citation="Example source",
        )

    extra_values = tmp_path / "extra.csv"
    extra_values.write_text(
        "time,flux\n0,1,extra\n1,2,extra\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="extra values"):
        load_numeric_csv(
            extra_values,
            x_column="time",
            y_column="flux",
            x_unit="day",
            y_unit="dimensionless",
            source_citation="Example source",
        )

    duplicate_header = tmp_path / "duplicate.csv"
    duplicate_header.write_text(
        "time,flux,flux\n0,1,2\n1,2,3\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="duplicate"):
        load_numeric_csv(
            duplicate_header,
            x_column="time",
            y_column="flux",
            x_unit="day",
            y_unit="dimensionless",
            source_citation="Example source",
        )


def test_hr_transform_uses_log_units_and_reverses_temperature_axis():
    dataset = make_dataset(
        x_name="effective_temperature",
        y_name="luminosity",
        x_unit="kelvin",
        y_unit="solar_luminosity",
        rows=(("6000", "0.1"), ("10000", "10")),
        source_citation="Example source & table",
    )
    plot = make_hr_diagram(dataset)
    assert plot.reverse_x
    assert plot.points[0].x == pytest.approx(math.log10(6000))
    assert plot.points[0].y == pytest.approx(-1)
    svg = render_svg(plot)
    assert "<svg" in svg
    assert "Example source &amp; table" in svg
    centers = [
        float(value)
        for value in re.findall(r'<circle cx="([^"]+)"', svg)
    ]
    assert centers[0] > centers[1]


def test_hr_transform_rejects_incompatible_and_nonpositive_data():
    incompatible = make_dataset(
        x_name="x",
        y_name="y",
        x_unit="meter",
        y_unit="watt",
        rows=(("1", "1"), ("2", "2")),
        source_citation="Example source",
    )
    with pytest.raises(ValueError, match="temperature and luminosity"):
        make_hr_diagram(incompatible)

    nonpositive = make_dataset(
        x_name="temperature",
        y_name="luminosity",
        x_unit="kelvin",
        y_unit="solar_luminosity",
        rows=(("0", "1"), ("6000", "2")),
        source_citation="Example source",
    )
    with pytest.raises(ValueError, match="must be positive"):
        make_hr_diagram(nonpositive)


def test_period_estimate_finds_sampled_sinusoid_and_reports_limitations():
    dataset = make_dataset(
        x_name="time",
        y_name="flux",
        x_unit="day",
        y_unit="dimensionless",
        rows=(
            (
                str(index),
                str(math.sin(2 * math.pi * index / 10)),
            )
            for index in range(100)
        ),
        source_citation="Synthetic test data",
    )
    result = estimate_period(
        dataset,
        minimum_frequency=0.05,
        maximum_frequency=0.2,
        frequency_count=301,
    )
    assert result.frequency == pytest.approx(0.1)
    assert result.frequency_unit == "1 / (day)"
    assert result.period == pytest.approx(10)
    assert result.period_unit == "day"
    assert result.sample_count == 100
    assert any("alias" in note for note in result.limitations)


def test_period_estimate_rejects_bad_units_times_and_constant_series():
    invalid_unit = make_dataset(
        x_name="position",
        y_name="flux",
        x_unit="meter",
        y_unit="dimensionless",
        rows=((str(index), str(index % 3)) for index in range(10)),
        source_citation="Synthetic test data",
    )
    with pytest.raises(ValueError, match="time unit"):
        estimate_period(
            invalid_unit,
            minimum_frequency=0.1,
            maximum_frequency=1,
        )

    duplicate_time = make_dataset(
        x_name="time",
        y_name="flux",
        x_unit="second",
        y_unit="dimensionless",
        rows=(("0", "1"), ("1", "2"), ("1", "3"), ("2", "4"), ("3", "5")),
        source_citation="Synthetic test data",
    )
    with pytest.raises(ValueError, match="strictly increasing"):
        estimate_period(
            duplicate_time,
            minimum_frequency=0.01,
            maximum_frequency=0.1,
        )

    constant = make_dataset(
        x_name="time",
        y_name="flux",
        x_unit="second",
        y_unit="dimensionless",
        rows=((str(index), "5") for index in range(10)),
        source_citation="Synthetic test data",
    )
    with pytest.raises(ValueError, match="non-constant"):
        estimate_period(
            constant,
            minimum_frequency=0.01,
            maximum_frequency=0.1,
        )
