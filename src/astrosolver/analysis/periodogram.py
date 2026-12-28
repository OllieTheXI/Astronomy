"""Small explicit-grid Lomb-Scargle period estimates for structured series."""

from dataclasses import dataclass
import math

import pint

from astrosolver.analysis.datasets import NumericDataset
from astrosolver.math_engine.unit_engine import unit_registry

_MAX_SAMPLES = 2_000
_MIN_GRID_SIZE = 16
_MAX_GRID_SIZE = 4_096


@dataclass(frozen=True)
class PeriodEstimate:
    frequency: float
    frequency_unit: str
    period: float
    period_unit: str
    normalized_power: float
    sample_count: int
    frequency_count: int
    method: str
    limitations: tuple[str, ...]


def estimate_period(
    dataset: NumericDataset,
    *,
    minimum_frequency: float,
    maximum_frequency: float,
    frequency_count: int = 1024,
) -> PeriodEstimate:
    """Estimate the strongest sinusoidal period on a caller-specified grid."""
    if len(dataset.points) < 5:
        raise ValueError("period estimation requires at least five samples")
    if len(dataset.points) > _MAX_SAMPLES:
        raise ValueError(
            f"period estimation is limited to {_MAX_SAMPLES} samples per call"
        )
    if (
        isinstance(minimum_frequency, bool)
        or not isinstance(minimum_frequency, (int, float))
        or isinstance(maximum_frequency, bool)
        or not isinstance(maximum_frequency, (int, float))
        or not math.isfinite(minimum_frequency)
        or not math.isfinite(maximum_frequency)
        or minimum_frequency <= 0
        or maximum_frequency <= minimum_frequency
    ):
        raise ValueError("frequency bounds must be finite, positive, and ordered")
    if (
        not isinstance(frequency_count, int)
        or isinstance(frequency_count, bool)
        or not _MIN_GRID_SIZE <= frequency_count <= _MAX_GRID_SIZE
    ):
        raise ValueError(
            f"frequency_count must be between {_MIN_GRID_SIZE} and "
            f"{_MAX_GRID_SIZE}"
        )
    try:
        unit_registry.Quantity(1, dataset.x_unit).to("second")
    except (
        pint.errors.DimensionalityError,
        pint.errors.UndefinedUnitError,
        ValueError,
    ) as error:
        raise ValueError("x-axis unit must be a time unit") from error

    times = [float(point.x) for point in dataset.points]
    values = [float(point.y) for point in dataset.points]
    if not all(math.isfinite(value) for value in (*times, *values)):
        raise ValueError("period inputs must fit finite floating-point values")
    if any(right <= left for left, right in zip(times, times[1:])):
        raise ValueError("sample times must be strictly increasing")
    if maximum_frequency * (times[-1] - times[0]) > 1e9:
        raise ValueError("frequency grid spans too many cycles for stable analysis")

    mean = math.fsum(values) / len(values)
    centered_values = [value - mean for value in values]
    variance = math.fsum(value * value for value in centered_values)
    if variance == 0:
        raise ValueError("period estimation requires non-constant measurements")

    shifted_times = [time - times[0] for time in times]
    step = (maximum_frequency - minimum_frequency) / (frequency_count - 1)
    best_frequency = 0.0
    best_power = -1.0
    for index in range(frequency_count):
        frequency = minimum_frequency + index * step
        angular_frequency = 2.0 * math.pi * frequency
        sine_sum = math.fsum(
            math.sin(2.0 * angular_frequency * time)
            for time in shifted_times
        )
        cosine_sum = math.fsum(
            math.cos(2.0 * angular_frequency * time)
            for time in shifted_times
        )
        tau = math.atan2(sine_sum, cosine_sum) / (2.0 * angular_frequency)
        phases = [
            angular_frequency * (time - tau)
            for time in shifted_times
        ]
        cosines = [math.cos(phase) for phase in phases]
        sines = [math.sin(phase) for phase in phases]
        cosine_power = math.fsum(
            cosine * cosine for cosine in cosines
        )
        sine_power = math.fsum(sine * sine for sine in sines)
        if cosine_power == 0 or sine_power == 0:
            continue
        cosine_projection = math.fsum(
            value * cosine
            for value, cosine in zip(centered_values, cosines)
        )
        sine_projection = math.fsum(
            value * sine
            for value, sine in zip(centered_values, sines)
        )
        power = (
            0.5
            * (
                cosine_projection**2 / cosine_power
                + sine_projection**2 / sine_power
            )
            / variance
        )
        if power > best_power:
            best_frequency = frequency
            best_power = power

    if best_frequency == 0:
        raise ValueError("frequency grid could not be evaluated")
    return PeriodEstimate(
        frequency=best_frequency,
        frequency_unit=f"1 / ({dataset.x_unit})",
        period=1.0 / best_frequency,
        period_unit=dataset.x_unit,
        normalized_power=best_power,
        sample_count=len(dataset.points),
        frequency_count=frequency_count,
        method="Lomb-Scargle, caller-specified uniform frequency grid",
        limitations=(
            "The strongest grid peak is exploratory and may be an alias.",
            "The frequency range and grid resolution are caller-selected.",
            "No false-alarm probability or period uncertainty is estimated.",
            "Floating-point arithmetic is used for this numerical analysis.",
        ),
    )
