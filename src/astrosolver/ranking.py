"""Inspectable, deterministic lexical ranking without learned parameters."""

from collections import Counter
from dataclasses import dataclass
import math
import re
import unicodedata
from collections.abc import Mapping, Sequence


@dataclass(frozen=True)
class RankingConfig:
    phrase_match_weight: float = 8.0
    bm25_weight: float = 1.0
    tfidf_weight: float = 1.0
    character_similarity_weight: float = 2.0
    fuzzy_similarity_floor: float = 0.42
    minimum_score: float = 1.0
    bm25_k1: float = 1.5
    bm25_b: float = 0.75
    feedback_weight: float = 6.0


DEFAULT_RANKING_CONFIG = RankingConfig()
_TOKEN_PATTERN = re.compile(r"[^\W_]+", re.UNICODE)
_STOP_WORDS = frozenset(
    {
        "a", "an", "and", "are", "as", "at", "be", "by", "can", "does",
        "compare", "contrast", "define", "describe", "difference", "explain",
        "for", "from", "how", "in", "is", "it", "me", "of", "on", "or",
        "properties", "show", "tell", "the", "to", "versus", "vs", "was", "what",
        "when", "where", "which", "who", "why", "with",
    }
)


@dataclass(frozen=True)
class RankingIndex:
    terms_by_id: dict[int, tuple[str, ...]]
    normalized_texts_by_id: dict[int, tuple[str, ...]]
    term_frequencies_by_id: dict[int, dict[str, int]]
    document_frequencies: dict[str, int]
    average_length: float
    character_ngrams_by_term: dict[str, tuple[str, ...]]


def normalize_term(text: str) -> str:
    """Normalize Unicode and punctuation consistently for lexical matching."""
    text = re.sub(r"[\u2010-\u2015\u2212]", " ", text)
    decomposed = unicodedata.normalize("NFKD", text).casefold()
    ascii_text = decomposed.encode("ascii", "ignore").decode("ascii")
    return " ".join(_TOKEN_PATTERN.findall(ascii_text))


def lexical_tokens(text: str) -> tuple[str, ...]:
    tokens = []
    for token in normalize_term(text).split():
        if token in _STOP_WORDS:
            continue
        tokens.append(_light_stem(token))
    return tuple(tokens)


def rank_documents(
    query: str,
    documents: Mapping[int, Sequence[str]],
    *,
    config: RankingConfig = DEFAULT_RANKING_CONFIG,
    include_fuzzy: bool = True,
    index: RankingIndex | None = None,
) -> dict[int, tuple[float, tuple[str, ...]]]:
    """Score records with BM25, exact phrases, and bounded n-gram matching."""
    if not isinstance(include_fuzzy, bool):
        raise TypeError("include_fuzzy must be a boolean")
    query_tokens = lexical_tokens(query)
    if not query_tokens or not documents:
        return {}
    raw_query_tokens = tuple(
        token
        for token in _content_tokens(query)
        if _light_stem(token) != token
    )

    index = index or build_ranking_index(documents)
    if set(index.terms_by_id) != set(documents):
        raise ValueError("ranking index does not match document IDs")
    count = len(index.terms_by_id)
    normalized_query = normalize_term(query)
    query_frequencies = Counter(query_tokens)
    query_vector = {
        token: (1.0 + math.log(frequency))
        * math.log(
            1.0
            + (count - index.document_frequencies.get(token, 0) + 0.5)
            / (index.document_frequencies.get(token, 0) + 0.5)
        )
        for token, frequency in query_frequencies.items()
    }
    query_norm = math.sqrt(sum(weight * weight for weight in query_vector.values()))
    scores: dict[int, tuple[float, tuple[str, ...]]] = {}

    for record_id in documents:
        tokens = index.terms_by_id[record_id]
        frequencies = index.term_frequencies_by_id[record_id]
        score = 0.0
        matched: set[str] = set()
        if tokens:
            for token in set(query_tokens):
                frequency = frequencies.get(token, 0)
                if not frequency:
                    continue
                matched.add(token)
                document_frequency = index.document_frequencies[token]
                inverse_frequency = math.log(
                    1.0
                    + (count - document_frequency + 0.5)
                    / (document_frequency + 0.5)
                )
                denominator = frequency + config.bm25_k1 * (
                    1.0
                    - config.bm25_b
                    + config.bm25_b
                    * len(tokens)
                    / max(index.average_length, 1.0)
                )
                score += config.bm25_weight * (
                    inverse_frequency
                    * frequency
                    * (config.bm25_k1 + 1.0)
                    / denominator
                )
            document_vector = {
                token: (1.0 + math.log(frequency))
                * math.log(
                    1.0
                    + (count - index.document_frequencies[token] + 0.5)
                    / (index.document_frequencies[token] + 0.5)
                )
                for token, frequency in frequencies.items()
                if token in query_vector
            }
            document_norm = math.sqrt(
                sum(weight * weight for weight in document_vector.values())
            )
            if document_norm and query_norm:
                cosine = sum(
                    weight * query_vector[token]
                    for token, weight in document_vector.items()
                ) / (document_norm * query_norm)
                score += config.tfidf_weight * cosine

        exact_alias = any(
            text and _contains_phrase(normalized_query, text)
            for text in index.normalized_texts_by_id[record_id]
        )
        if exact_alias:
            score += config.phrase_match_weight

        fuzzy_score, fuzzy_matches = (
            _fuzzy_token_score(
                query_tokens,
                tokens,
                config.fuzzy_similarity_floor,
                index.character_ngrams_by_term,
            )
            if include_fuzzy
            else (0.0, set())
        )
        if include_fuzzy:
            raw_document_tokens = tuple(
                token
                for text in index.normalized_texts_by_id[record_id]
                for token in _content_tokens(text)
            )
            raw_fuzzy_score, raw_fuzzy_matches = _fuzzy_token_score(
                raw_query_tokens,
                raw_document_tokens,
                config.fuzzy_similarity_floor,
                transpositions_only=True,
            )
            if raw_fuzzy_score > fuzzy_score:
                fuzzy_score, fuzzy_matches = (
                    raw_fuzzy_score,
                    raw_fuzzy_matches,
                )
            elif raw_fuzzy_score == fuzzy_score:
                fuzzy_matches.update(raw_fuzzy_matches)
        score += config.character_similarity_weight * fuzzy_score
        matched.update(fuzzy_matches)
        if score >= config.minimum_score:
            scores[record_id] = (score, tuple(sorted(matched)))
    return scores


def build_ranking_index(
    documents: Mapping[int, Sequence[str]],
) -> RankingIndex:
    terms_by_id = {
        record_id: tuple(
            token
            for text in texts
            for token in lexical_tokens(text)
        )
        for record_id, texts in documents.items()
    }
    frequencies_by_id = {
        record_id: dict(Counter(tokens))
        for record_id, tokens in terms_by_id.items()
    }
    document_frequencies = dict(
        Counter(
            token
            for tokens in terms_by_id.values()
            for token in set(tokens)
        )
    )
    count = len(terms_by_id)
    average_length = (
        sum(len(tokens) for tokens in terms_by_id.values()) / count
        if count
        else 0.0
    )
    candidate_terms = {
        token
        for tokens in terms_by_id.values()
        for token in tokens
        if len(token) >= 5
    }
    return RankingIndex(
        terms_by_id=terms_by_id,
        normalized_texts_by_id={
            record_id: tuple(normalize_term(text) for text in texts)
            for record_id, texts in documents.items()
        },
        term_frequencies_by_id=frequencies_by_id,
        document_frequencies=document_frequencies,
        average_length=average_length,
        character_ngrams_by_term={
            token: tuple(sorted(_character_ngrams(token, 3)))
            for token in candidate_terms
        },
    )


def character_ngram_similarity(left: str, right: str, n: int = 3) -> float:
    """Return Jaccard similarity over padded character n-grams."""
    left_grams = _character_ngrams(normalize_term(left), n)
    right_grams = _character_ngrams(normalize_term(right), n)
    if not left_grams or not right_grams:
        return 0.0
    return len(left_grams & right_grams) / len(left_grams | right_grams)


def has_content_support(
    query: str,
    evidence_texts: Sequence[str],
    *,
    minimum_coverage: float = 0.5,
    minimum_supported_terms: int = 1,
    subject_texts: Sequence[str] = (),
) -> bool:
    """Require evidence text to cover the query's meaningful terms."""
    query_terms = set(_content_tokens(query))
    if not query_terms or not evidence_texts:
        return False
    minimum_supported_terms = min(minimum_supported_terms, len(query_terms))
    evidence_terms = {
        token
        for text in evidence_texts
        for token in (*_content_tokens(text), *lexical_tokens(text))
    }

    def matches_term(token: str, terms: set[str]) -> bool:
        return token in terms or any(
            _token_similarity(token, candidate) >= 0.42
            for candidate in terms
            if len(token) >= 5 and len(candidate) >= 5
        )

    supported_terms = {
        token for token in query_terms if matches_term(token, evidence_terms)
    }
    if subject_texts:
        subject_terms = {
            token
            for text in subject_texts
            for token in (*_content_tokens(text), *lexical_tokens(text))
        }
        subject_query_terms = {
            token for token in query_terms if matches_term(token, subject_terms)
        }
        non_subject_terms = query_terms - subject_query_terms
        if non_subject_terms and not (non_subject_terms & supported_terms):
            return False
    supported = len(supported_terms)
    return (
        supported >= minimum_supported_terms
        and supported / len(query_terms) >= minimum_coverage
    )


def _fuzzy_token_score(
    query_tokens: Sequence[str],
    document_tokens: Sequence[str],
    threshold: float,
    cached_ngrams: Mapping[str, Sequence[str]] | None = None,
    *,
    transpositions_only: bool = False,
) -> tuple[float, set[str]]:
    fuzzy_matches: set[str] = set()
    total = 0.0
    candidates = tuple(dict.fromkeys(document_tokens))
    for query_token in set(query_tokens):
        if len(query_token) < 5:
            continue
        best_token = ""
        best_similarity = 0.0
        for candidate in candidates:
            if candidate == query_token or len(candidate) < 5:
                continue
            if transpositions_only:
                similarity = _adjacent_transposition_similarity(
                    query_token,
                    candidate,
                )
            elif cached_ngrams is None:
                similarity = _token_similarity(query_token, candidate)
            else:
                left = _character_ngrams(query_token, 3)
                right = set(cached_ngrams.get(candidate, ()))
                ngram_similarity = (
                    len(left & right) / len(left | right)
                    if left and right
                    else 0.0
                )
                similarity = max(
                    ngram_similarity,
                    _adjacent_transposition_similarity(
                        query_token,
                        candidate,
                    ),
                )
            if similarity > best_similarity:
                best_similarity = similarity
                best_token = candidate
        if best_similarity >= threshold:
            fuzzy_matches.add(f"{query_token}~{best_token}")
            total += best_similarity
    return total, fuzzy_matches


def _character_ngrams(text: str, n: int) -> set[str]:
    padded = f"  {text}  "
    if len(padded) < n:
        return {padded}
    return {padded[index:index + n] for index in range(len(padded) - n + 1)}


def _content_tokens(text: str) -> tuple[str, ...]:
    return tuple(
        token
        for token in normalize_term(text).split()
        if token not in _STOP_WORDS
    )


def _token_similarity(left: str, right: str) -> float:
    return max(
        character_ngram_similarity(left, right),
        _adjacent_transposition_similarity(left, right),
    )


def _adjacent_transposition_similarity(left: str, right: str) -> float:
    if len(left) != len(right):
        return 0.0
    differences = [
        index
        for index, (left_character, right_character) in enumerate(
            zip(left, right)
        )
        if left_character != right_character
    ]
    if (
        len(differences) == 2
        and differences[1] == differences[0] + 1
        and left[differences[0]] == right[differences[1]]
        and left[differences[1]] == right[differences[0]]
    ):
        return (len(left) - 1) / len(left)
    return 0.0


def _contains_phrase(text: str, phrase: str) -> bool:
    return f" {phrase} " in f" {text} "


def _light_stem(token: str) -> str:
    if len(token) > 5 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) > 5 and token.endswith("ing"):
        return token[:-3]
    if len(token) > 4 and token.endswith("ed"):
        return token[:-2]
    if len(token) > 4 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token
