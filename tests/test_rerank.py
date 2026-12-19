from policyqa.retrieval.rerank import FastReranker


def test_constructing_does_not_load_the_model():
    # A real load of this name would raise, so passing proves nothing was loaded.
    FastReranker("no-such/model", "/nonexistent")


def test_no_texts_gives_no_scores_without_loading_the_model():
    assert FastReranker("no-such/model", "/nonexistent").scores("a question", []) == []
