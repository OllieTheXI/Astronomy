"""Conservative significant-figure reporting for scientific calculations."""

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_EVEN, localcontext


@dataclass(frozen=True)
class SignificantFigureInfo:
    input_significant_figures: dict[str, int]
    reported_significant_figures: int | None
    policy: str


def count_significant_figures(value: str) -> int:
    text = value.strip().lower().lstrip("+-")
    mantissa = text.split("e", maxsplit=1)[0]
    digits = mantissa.replace(".", "").lstrip("0")
    if not digits:
        return 1
    if "." in mantissa:
        return len(digits.rstrip("0")) + (
            len(digits) - len(digits.rstrip("0"))
        )
    return max(1, len(digits.rstrip("0")))


def round_to_significant_figures(value: Decimal, figures: int) -> Decimal:
    if figures < 1:
        raise ValueError("significant figures must be positive")
    if value == 0:
        return Decimal(0)
    quantum = Decimal(1).scaleb(value.adjusted() - figures + 1)
    with localcontext() as context:
        context.prec = max(figures + 5, len(value.as_tuple().digits) + 5)
        return value.quantize(quantum, rounding=ROUND_HALF_EVEN)


def precision_for_inputs(values: dict[str, str]) -> SignificantFigureInfo:
    input_figures = {
        name: count_significant_figures(value) for name, value in values.items()
    }
    reported = min(input_figures.values()) if input_figures else None
    return SignificantFigureInfo(
        input_significant_figures=input_figures,
        reported_significant_figures=reported,
        policy=(
            "Report no more significant figures than the least precise "
            "measured input; defined constants do not limit reported precision. "
            "This is a display rule, not an uncertainty propagation model."
        ),
    )
