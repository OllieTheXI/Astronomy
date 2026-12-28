"""Offline question workflow without automatic value or equation guessing."""

from dataclasses import dataclass
import sqlite3
from typing import Any

from astrosolver.math_engine.calculator import CalculationResult, calculate
from astrosolver.math_engine.expression_parser import load_equation_definition
from astrosolver.parser import EquationMatch
from astrosolver.retrieval import KnowledgeResult, KnowledgeRetriever


@dataclass(frozen=True)
class ServiceResponse:
    status: str
    knowledge: KnowledgeResult
    calculation: CalculationResult | None = None
    clarification_prompt: str | None = None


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
