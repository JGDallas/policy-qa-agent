from policyqa.retrieval.fuse import rrf
from policyqa.retrieval.search import Passage


def passage(chunk_id: int) -> Passage:
    return Passage(
        chunk_id, "doc", "Title", "Pub", "https://example.org", "Section", 1, "text", 0.5
    )


def ids(passages: list[Passage]) -> list[int]:
    return [p.chunk_id for p in passages]


def test_a_passage_ranked_first_in_two_lists_beats_one_ranked_first_in_one():
    fused = rrf([[passage(1), passage(2)], [passage(1), passage(3)]], k=3)
    assert ids(fused)[0] == 1


def test_scores_are_the_sum_of_reciprocal_ranks():
    fused = rrf([[passage(1), passage(2)], [passage(2)]], k=2, c=60)
    scores = {p.chunk_id: p.score for p in fused}
    assert scores[1] == 1 / 61
    assert scores[2] == 1 / 62 + 1 / 61
    assert ids(fused) == [2, 1]


def test_a_passage_in_one_list_only_is_kept():
    fused = rrf([[passage(1)], [passage(2)]], k=5)
    assert set(ids(fused)) == {1, 2}


def test_equal_scores_order_by_chunk_id():
    fused = rrf([[passage(9)], [passage(4)]], k=2)
    assert ids(fused) == [4, 9]


def test_k_truncates():
    fused = rrf([[passage(1), passage(2), passage(3)]], k=2)
    assert ids(fused) == [1, 2]


def test_empty_input_gives_nothing():
    assert rrf([], k=3) == []
    assert rrf([[], []], k=3) == []


def test_a_smaller_c_lifts_a_strong_hit_in_one_list_over_a_middling_hit_in_both():
    # Passage 1 is 8th in the second list only; passage 2 is 22nd in one list and 44th in the
    # other. This is the shape of the eval question s01, which c=60 dropped.
    first = [passage(100 + i) for i in range(50)]
    second = [passage(200 + i) for i in range(50)]
    second[7] = passage(1)
    first[21] = second[43] = passage(2)
    usual = ids(rrf([first, second], k=100))
    assert usual.index(2) < usual.index(1)
    smaller = ids(rrf([first, second], k=100, c=10))
    assert smaller.index(1) < smaller.index(2)
