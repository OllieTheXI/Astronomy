from astrosolver.ranking import (
    character_ngram_similarity,
    normalize_term,
    rank_documents,
)


def test_normalization_and_character_similarity_are_unicode_aware():
    assert normalize_term("H–R Diagram") == "h r diagram"
    assert character_ngram_similarity("stellar", "stellr") > 0.4


def test_bm25_and_fuzzy_matching_are_stable_and_rank_relevant_records():
    documents = {
        1: ("Stellar parallax", "annual geometric distance method"),
        2: ("Starburst galaxy", "intense star formation"),
        3: ("Galaxy distance", "distance estimation methods"),
    }

    scores = rank_documents("explain stellr parallax", documents)
    reordered = rank_documents(
        "explain stellr parallax",
        {3: documents[3], 2: documents[2], 1: documents[1]},
    )

    assert 1 in scores
    assert 2 not in scores
    assert scores[1][0] == reordered[1][0]
    assert any(term.startswith("stellr~") for term in scores[1][1])


def test_fuzzy_matching_recovers_an_adjacent_transposition_without_lexical_fallback():
    documents = {1: ("Cepheid period-luminosity relation",)}

    fuzzy_scores = rank_documents("Define a cephied.", documents)
    lexical_scores = rank_documents(
        "Define a cephied.",
        documents,
        include_fuzzy=False,
    )

    assert 1 in fuzzy_scores
    assert any(term.startswith("cephied~") for term in fuzzy_scores[1][1])
    assert lexical_scores == {}
