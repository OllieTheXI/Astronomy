"""Plot-ready H-R transforms and dependency-free SVG rendering."""

from dataclasses import dataclass
from decimal import Decimal
from html import escape
import math

import pint

from astrosolver.analysis.datasets import NumericDataset
from astrosolver.math_engine.unit_engine import unit_registry


@dataclass(frozen=True)
class PlotPoint:
    x: float
    y: float
    label: str = ""


@dataclass(frozen=True)
class PlotData:
    title: str
    x_label: str
    y_label: str
    points: tuple[PlotPoint, ...]
    source_citation: str
    reverse_x: bool = False


def make_hr_diagram(dataset: NumericDataset) -> PlotData:
    """Transform positive temperature/luminosity measurements to log axes."""
    points = []
    for index, point in enumerate(dataset.points, start=1):
        try:
            temperature = unit_registry.Quantity(
                point.x,
                unit_registry.parse_units(dataset.x_unit),
            ).to("kelvin")
            luminosity = unit_registry.Quantity(
                point.y,
                unit_registry.parse_units(dataset.y_unit),
            ).to("solar_luminosity")
        except (
            pint.errors.DimensionalityError,
            pint.errors.UndefinedUnitError,
            ValueError,
        ) as error:
            raise ValueError(
                "H-R diagram axes require temperature and luminosity units"
            ) from error
        if temperature.magnitude <= 0 or luminosity.magnitude <= 0:
            raise ValueError(
                "H-R diagram temperature and luminosity must be positive"
            )
        log_temperature = float(Decimal(temperature.magnitude).log10())
        log_luminosity = float(Decimal(luminosity.magnitude).log10())
        if not math.isfinite(log_temperature) or not math.isfinite(
            log_luminosity
        ):
            raise ValueError("H-R diagram values must map to finite log values")
        points.append(
            PlotPoint(log_temperature, log_luminosity, str(index))
        )
    return PlotData(
        title="Hertzsprung-Russell diagram",
        x_label="log10(Effective temperature / K)",
        y_label="log10(Luminosity / solar luminosity)",
        points=tuple(points),
        source_citation=dataset.source_citation,
        reverse_x=True,
    )


def render_svg(
    plot: PlotData,
    *,
    width: int = 800,
    height: int = 600,
) -> str:
    if (
        not isinstance(width, int)
        or isinstance(width, bool)
        or not isinstance(height, int)
        or isinstance(height, bool)
        or not 240 <= width <= 5_000
        or not 240 <= height <= 5_000
    ):
        raise ValueError("SVG dimensions must be between 240 and 5000 pixels")
    if len(plot.points) < 2:
        raise ValueError("plot requires at least two points")
    if not all(
        math.isfinite(point.x) and math.isfinite(point.y)
        for point in plot.points
    ):
        raise ValueError("plot coordinates must be finite")

    margin_left, margin_right = 82, 24
    margin_top, margin_bottom = 54, 74
    x_values = [point.x for point in plot.points]
    y_values = [point.y for point in plot.points]
    x_min, x_max = _bounds(min(x_values), max(x_values))
    y_min, y_max = _bounds(min(y_values), max(y_values))
    plot_width = width - margin_left - margin_right
    plot_height = height - margin_top - margin_bottom

    def coordinates(point: PlotPoint) -> tuple[float, float]:
        x_fraction = (point.x - x_min) / (x_max - x_min)
        if plot.reverse_x:
            x_fraction = 1.0 - x_fraction
        y_fraction = (point.y - y_min) / (y_max - y_min)
        return (
            margin_left + x_fraction * plot_width,
            margin_top + (1.0 - y_fraction) * plot_height,
        )

    circles = []
    for point in plot.points:
        x, y = coordinates(point)
        circles.append(
            f'<circle cx="{x:.3f}" cy="{y:.3f}" r="4" '
            f'data-label="{escape(point.label, quote=True)}" />'
        )
    return "\n".join(
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" '
            f'height="{height}" viewBox="0 0 {width} {height}">',
            f"<title>{escape(plot.title)}</title>",
            f"<desc>Source: {escape(plot.source_citation)}</desc>",
            '<g fill="none" stroke="#333" stroke-width="1">',
            f'<path d="M {margin_left} {margin_top} V '
            f'{height - margin_bottom} H {width - margin_right}" />',
            "</g>",
            '<g fill="#245b8f" stroke="#fff" stroke-width="1">',
            *circles,
            "</g>",
            f'<text x="{width / 2:.1f}" y="{height - 20}" '
            f'text-anchor="middle">{escape(plot.x_label)}</text>',
            f'<text x="20" y="{height / 2:.1f}" '
            f'text-anchor="middle" transform="rotate(-90 20 '
            f'{height / 2:.1f})">{escape(plot.y_label)}</text>',
            "</svg>",
        )
    )


def _bounds(minimum: float, maximum: float) -> tuple[float, float]:
    if minimum == maximum:
        padding = max(abs(minimum) * 0.05, 0.5)
        return minimum - padding, maximum + padding
    padding = (maximum - minimum) * 0.05
    return minimum - padding, maximum + padding
