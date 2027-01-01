"""Immutable result types used by the deterministic question parser."""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Token:
    text: str
    kind: str
    start: int
    end: int


@dataclass(frozen=True)
class NormalizedUnit:
    original: str
    unit: str | None
    ambiguous: bool = False
    candidates: tuple[str, ...] = ()


@dataclass(frozen=True)
class ParsedQuantity:
    raw_value: str
    value: str
    raw_unit: str | None
    normalized_unit: str | None
    start: int
    end: int
    ambiguity: str | None = None
    unit_candidates: tuple[str, ...] = ()


@dataclass(frozen=True)
class ObjectMatch:
    object_id: int
    primary_name: str
    object_type: str
    matched_text: str
    score: float = 0.0


@dataclass(frozen=True)
class ConceptMatch:
    concept_id: int
    name: str
    matched_term: str
    verification_status: str
    score: float = 0.0


@dataclass(frozen=True)
class EquationMatch:
    equation_id: int
    name: str
    score: float
    matched_terms: tuple[str, ...]
    verification_status: str


@dataclass(frozen=True)
class IntentLabel:
    name: str
    confidence: float
    matched_cues: tuple[str, ...] = ()


@dataclass(frozen=True)
class FactLookupIntent:
    object_names: list[str]
    property_name: str
    is_comparison: bool


@dataclass(frozen=True)
class ParsedQuestion:
    original_text: str
    normalized_text: str
    tokens: tuple[Token, ...]
    quantities: tuple[ParsedQuantity, ...]
    intent: str
    object_matches: tuple[ObjectMatch, ...]
    concept_matches: tuple[ConceptMatch, ...]
    equation_matches: tuple[EquationMatch, ...]
    target_symbol: str | None
    target_candidates: tuple[str, ...]
    ambiguities: tuple[str, ...]
    fact_lookup_intent: FactLookupIntent = field(
        default_factory=lambda: FactLookupIntent([], "generic", False)
    )
    intent_labels: tuple[IntentLabel, ...] = ()
    primary_noun_chunks: tuple[str, ...] = ()

    @property
    def object_names(self) -> list[str]:
        return self.fact_lookup_intent.object_names

    @property
    def property_name(self) -> str:
        return self.fact_lookup_intent.property_name

    @property
    def is_comparison(self) -> bool:
        return self.fact_lookup_intent.is_comparison
