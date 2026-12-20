from policyqa.retrieval.rerank import FastReranker


def test_constructing_does_not_load_the_model():
    # A real load of this name would raise, so passing proves nothing was loaded.
    FastReranker("no-such/model", "/nonexistent")


def test_no_texts_gives_no_scores_without_loading_the_model():
    assert FastReranker("no-such/model", "/nonexistent").scores("a question", []) == []


def test_scores_come_back_as_floats_in_order_with_inputs_passed_through():
    calls = []

    class FakeModel:
        def rerank(self, query, texts):
            calls.append((query, texts))
            return iter([3, 1, 2])  # ints from an iterator, as a real model may yield

    reranker = FastReranker("no-such/model", "/nonexistent")
    reranker._model = FakeModel()
    scores = reranker.scores("a question", ["one", "two", "three"])
    assert scores == [3.0, 1.0, 2.0]
    assert all(type(score) is float for score in scores)
    assert calls == [("a question", ["one", "two", "three"])]
