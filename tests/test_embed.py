from conftest import FakeEmbedder

from policyqa.ingest.chunk import Chunk
from policyqa.ingest.embed import passage_text


def dot(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def test_passage_text_puts_title_and_section_before_the_text():
    chunk = Chunk(0, "Scope > Purpose", "Purpose", 3, "Wash hands.")
    assert passage_text("Hand Hygiene Policy", chunk) == (
        "Hand Hygiene Policy | Scope > Purpose\nWash hands."
    )


def test_fake_embedder_vectors_have_384_values():
    vector = FakeEmbedder().embed_query("wash your hands")
    assert len(vector) == 384


def test_texts_that_share_words_are_closer():
    fake = FakeEmbedder()
    base, similar, unrelated = fake.embed_passages(
        ["clean hands with soap", "hands need soap", "visiting hours end at nine"]
    )
    assert dot(base, similar) > dot(base, unrelated)
