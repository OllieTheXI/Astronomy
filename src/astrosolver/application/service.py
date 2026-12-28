"""Offline question workflow without automatic value or equation guessing."""

from dataclasses import dataclass
from collections.abc import Mapping, Sequence
import sqlite3
from typing import Any

from astrosolver.math_engine.calculator import CalculationResult, calculate
from astrosolver.math_engine.expression_parser import load_equation_definition
from astrosolver.db.object_repository import ObjectRepository
from astrosolver.parser import EquationMatch, FactLookupIntent
from astrosolver.retrieval import KnowledgeResult, KnowledgeRetriever


@dataclass(frozen=True)
class ServiceResponse:
    status: str
    knowledge: KnowledgeResult
    calculation: CalculationResult | None = None
    clarification_prompt: str | None = None
    fact_lookup_answer: str | None = None


class AstroSolverService:
    """Coordinate deterministic retrieval and explicitly parameterized math."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def answer(
        self,
        question: str,
        *,
        known_values: dict[str, Any] | None = None,
        target_variable: str | None = None,
        equation_id: int | None = None,
        allow_unverified: bool = False,
    ) -> ServiceResponse:
        knowledge = KnowledgeRetriever(self._connection).retrieve(question)
        parsed = knowledge.parsed_question
        fact_intent = parsed.fact_lookup_intent
        explicit_calculation_inputs = (
            bool(known_values)
            or equation_id is not None
            or target_variable is not None
        )
        if fact_intent.is_comparison and not (
            parsed.intent == "calculate" and explicit_calculation_inputs
        ):
            return ServiceResponse(status="comparison", knowledge=knowledge)
        if (
            fact_intent.object_names
            and fact_intent.property_name != "generic"
            and (parsed.intent != "calculate" or not explicit_calculation_inputs)
        ):
            fact_answer = execute_fact_lookup(
                fact_intent,
                ObjectRepository(self._connection),
            )
            return ServiceResponse(
                status="fact_lookup",
                knowledge=knowledge,
                fact_lookup_answer=fact_answer,
            )
        if parsed.intent != "calculate":
            return ServiceResponse(status="knowledge", knowledge=knowledge)

        match = self._select_equation(parsed, equation_id)
        if match is None:
            return ServiceResponse(
                status="clarification_required",
                knowledge=knowledge,
                clarification_prompt=(
                    "No sourced equation matched clearly. Specify the "
                    "relationship or equation you want to use."
                ),
            )
        if equation_id is None and _top_equation_tie(parsed, match):
            tied = tuple(
                item.name
                for item in parsed.equation_matches
                if item.score == match.score
            )
            return ServiceResponse(
                status="clarification_required",
                knowledge=knowledge,
                clarification_prompt=(
                    "Several equations match equally well: "
                    + ", ".join(tied)
                    + ". Specify an equation."
                ),
            )

        selected_target = (
            target_variable
            if target_variable is not None
            else parsed.target_symbol
        )
        if selected_target is None:
            return ServiceResponse(
                status="clarification_required",
                knowledge=knowledge,
                clarification_prompt=(
                    "Specify which variable to calculate."
                ),
            )

        definition = load_equation_definition(
            self._connection,
            match.equation_id,
        )
        result = calculate(
            definition,
            known_values if known_values is not None else {},
            selected_target,
            allow_unverified=allow_unverified,
        )
        return ServiceResponse(
            status=(
                "calculated"
                if result.status == "success"
                else result.status
            ),
            knowledge=knowledge,
            calculation=result,
        )

    @staticmethod
    def _select_equation(
        parsed: ParsedQuestion,
        equation_id: int | None,
    ) -> EquationMatch | None:
        if equation_id is not None:
            for match in parsed.equation_matches:
                if match.equation_id == equation_id:
                    return match
            raise ValueError(
                "requested equation is not among the matched database equations"
            )
        return parsed.equation_matches[0] if parsed.equation_matches else None


def _top_equation_tie(
    parsed: ParsedQuestion,
    selected: EquationMatch,
) -> bool:
    return sum(
        match.score == selected.score
        for match in parsed.equation_matches
    ) > 1


def execute_fact_lookup(
    intent: FactLookupIntent,
    repo: ObjectRepository,
) -> str:
    """Return only stored, sourced object facts matching the requested property."""
    answers: list[str] = []
    for object_name in intent.object_names:
        objects = repo.find_objects_by_name(object_name)
        if len(objects) != 1:
            answers.append(
                f"No verifiable data: object {object_name!r} "
                f"{'was not found' if not objects else 'is ambiguous'}."
            )
            continue
        astronomical_object = objects[0]
        if intent.property_name == "generic":
            answers.append(_format_object_summary(astronomical_object, repo))
            continue

        measurements = [
            measurement
            for measurement in repo.get_object_measurements(
                astronomical_object.object_id
            )
            if measurement.property_name.casefold()
            == intent.property_name.casefold()
        ]
        if not measurements:
            answers.append(
                f"No verifiable data for {intent.property_name} "
                f"for {astronomical_object.primary_name}."
            )
            continue
        for measurement in measurements:
            citation = repo.get_source(measurement.source_id).citation
            answers.append(
                _format_fact_line(
                    astronomical_object.primary_name,
                    measurement,
                    citation,
                )
            )
    return "\n".join(answers) or "No verifiable data: no object was identified."


def generate_comparison_matrix(
    objects: Sequence[Any],
    unit_engine: Any,
    property_name: str | None = None,
) -> dict[str, list[str]]:
    """Build a citation-preserving property matrix using the first available unit."""
    measurements_by_object = [
        _measurements_by_property(obj) for obj in objects
    ]
    properties = sorted(
        {
            prop
            for grouped in measurements_by_object
            for prop in grouped
            if property_name is None
            or prop.casefold() == property_name.casefold()
        }
    )
    matrix = {
        "Property": [
            getattr(obj, "primary_name", getattr(obj, "name", "Unknown object"))
            for obj in objects
        ]
    }
    for prop in properties:
        rows = [grouped.get(prop, []) for grouped in measurements_by_object]
        baseline_unit = next(
            (
                _measurement_value(measurement, "unit")
                for measurements in rows
                for measurement in measurements
                if _measurement_value(measurement, "unit")
            ),
            None,
        )
        cells = [
            (
                "N/A"
                if not measurements
                else " | ".join(
                    _format_comparison_measurement(
                        measurement,
                        baseline_unit,
                        unit_engine,
                    )
                    for measurement in measurements
                )
            )
            for measurements in rows
        ]
        matrix[prop.replace("_", " ").title()] = cells
    return matrix


def _format_object_summary(astronomical_object: Any, repo: ObjectRepository) -> str:
    description = astronomical_object.description or (
        f"Listed as a {astronomical_object.object_type}."
    )
    citations = [
        repo.get_source(link.source_id).citation
        for link in repo.list_object_sources()
        if link.object_id == astronomical_object.object_id
    ]
    if not citations:
        return (
            f"No verifiable summary is available for "
            f"{astronomical_object.primary_name}."
        )
    return (
        f"{astronomical_object.primary_name}: {description} "
        f"Source: {', '.join(dict.fromkeys(citations))}"
    )


def _format_fact_line(
    object_name: str,
    measurement: Any,
    citation: str,
) -> str:
    value = measurement.value
    if measurement.uncertainty_plus is not None or (
        measurement.uncertainty_minus is not None
    ):
        value += (
            f" +{measurement.uncertainty_plus or 'N/A'}"
            f"/-{measurement.uncertainty_minus or 'N/A'}"
        )
    elif measurement.uncertainty is not None:
        value += f" +/- {measurement.uncertainty}"
    value += f" {measurement.unit}"

    qualifiers = []
    for label, field in (
        ("method", measurement.measurement_method),
        ("band", measurement.band),
        ("epoch", measurement.epoch),
        ("verification", measurement.verification_status),
    ):
        if field:
            qualifiers.append(f"{label}: {field}")
    detail = f" ({'; '.join(qualifiers)})" if qualifiers else ""
    return (
        f"{object_name} {measurement.property_name}: {value}{detail} "
        f"| {citation}"
    )


def _measurements_by_property(obj: Any) -> dict[str, list[Any]]:
    measurements = getattr(obj, "measurements", ())
    grouped: dict[str, list[Any]] = {}
    for measurement in measurements:
        prop = _measurement_value(measurement, "property_name")
        if isinstance(prop, str):
            grouped.setdefault(prop.casefold(), []).append(measurement)
    return grouped


def _measurement_value(measurement: Any, name: str) -> Any:
    if isinstance(measurement, Mapping):
        if name == "measurement_method":
            return measurement.get(name, measurement.get("method"))
        return measurement.get(name)
    if name == "measurement_method":
        return getattr(
            measurement,
            name,
            getattr(measurement, "method", None),
        )
    return getattr(measurement, name, None)


def _format_comparison_measurement(
    measurement: Any,
    baseline_unit: str | None,
    unit_engine: Any,
) -> str:
    value = str(_measurement_value(measurement, "value"))
    source_unit = _measurement_value(measurement, "unit")
    if not isinstance(source_unit, str) or baseline_unit is None:
        return "N/A (unit unavailable)"

    converted = source_unit != baseline_unit
    try:
        if converted:
            value = unit_engine.convert(value, source_unit, baseline_unit)
        uncertainty = _format_comparison_uncertainty(
            measurement,
            source_unit,
            baseline_unit,
            unit_engine,
        )
    except ValueError:
        return f"N/A (incompatible units: {source_unit}, {baseline_unit})"

    cell = f"{value}{uncertainty} {baseline_unit}"
    if converted:
        cell += "*"
    qualifiers = []
    for label, field in (
        ("band", "band"),
        ("epoch", "epoch"),
        ("method", "measurement_method"),
        ("verification", "verification_status"),
    ):
        qualifier = _measurement_value(measurement, field)
        if qualifier:
            qualifiers.append(f"{label}={qualifier}")
    if qualifiers:
        cell += f" ({', '.join(qualifiers)})"
    citation = _measurement_value(measurement, "source_citation")
    if citation:
        cell += f" [{citation}]"
    else:
        cell += " [source citation unavailable]"
    return cell


def _format_comparison_uncertainty(
    measurement: Any,
    source_unit: str,
    baseline_unit: str,
    unit_engine: Any,
) -> str:
    plus = _measurement_value(measurement, "uncertainty_plus")
    minus = _measurement_value(measurement, "uncertainty_minus")
    symmetric = _measurement_value(measurement, "uncertainty")
    if plus is not None or minus is not None:
        if source_unit != baseline_unit:
            if plus is not None:
                plus = unit_engine.convert(str(plus), source_unit, baseline_unit)
            if minus is not None:
                minus = unit_engine.convert(str(minus), source_unit, baseline_unit)
        return (
            f" +{plus if plus is not None else 'N/A'}"
            f"/-{minus if minus is not None else 'N/A'}"
        )
    if symmetric is not None:
        if source_unit != baseline_unit:
            symmetric = unit_engine.convert(
                str(symmetric),
                source_unit,
                baseline_unit,
            )
        return f" +/- {symmetric}"
    return ""
