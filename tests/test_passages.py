"""Unit tests for choosing the passages an answer quotes, using synthetic runbook passages."""

import pytest

from src.models import DocumentChunk
from src.passages import MAX_PAGE_CHARS, select_passages
from src.vector_store import InMemoryVectorStore


def make(page: str, content: str, number: int = 0) -> DocumentChunk:
    return DocumentChunk(chunk_id=f"{page}-c{number}", source_file=page, content=f"[{page} > S]\n{content}", path=page)


def select(query, *candidates, page=(), score=None):
    def following(chunk, count):
        place = [c.chunk_id for c in page].index(chunk.chunk_id)
        return list(page[place + 1 : place + 1 + count])

    chosen = select_passages(query, list(candidates), keep=5, following=following, score=score)
    return [chunk.chunk_id for chunk, _ in chosen]


def test_passages_below_even_odds_are_dropped():
    strong, close, weak = (make(name, f"The queue is full on {name}.") for name in ("one", "two", "three"))
    assert select("queue full", (strong, 0.98), (close, 0.8), (weak, 0.2)) == ["one-c0", "two-c0"]


@pytest.mark.parametrize("score", [0.0, -1.5])
def test_the_best_passage_is_kept_whatever_its_score(score):
    assert select("queue full", (make("q", "The queue is full."), score)) == ["q-c0"]


def test_passages_sharing_no_word_with_the_question_are_dropped():
    assert select("bake a chocolate cake", (make("q", "The queue is full."), 0.9)) == []


def test_repeated_passage_is_shown_once_but_a_different_path_is_kept():
    text = "Kubelet logs are here:\n\n`/host/var/log/kubelet.log`"
    first, copy = make("one", text), make("copy", text)
    other = make("two", "Kubelet logs are here:\n\n`/var/log/kubelet.log`")
    assert select("kubelet logs", (first, 0.99), (copy, 0.98), (other, 0.97)) == ["one-c0", "two-c0"]


def test_near_tie_goes_to_the_page_the_first_search_put_on_top():
    alert, other = make("alert", "Queue down alert."), make("other", "The queue is down.")
    filler = [(make(f"f{i}", "nothing"), 0.01) for i in range(5)]
    assert select("queue down", (alert, 0.990), *filler, (other, 0.995)) == ["alert-c0", "other-c0"]


def test_clearly_better_page_wins_from_a_lower_place():
    weak, strong = make("weak", "Queue notes."), make("strong", "The queue is down.")
    assert select("queue down", (weak, 0.6), (strong, 0.999)) == ["strong-c0", "weak-c0"]


def test_passages_of_the_first_page_stay_together():
    a0, b0, a1 = make("a", "Queue is full."), make("b", "Queue is slow."), make("a", "Drain the queue.", 1)
    assert select("queue", (a0, 0.99), (b0, 0.98), (a1, 0.97)) == ["a-c0", "a-c1", "b-c0"]


def test_related_next_section_is_added_and_an_unrelated_one_is_not():
    page = [make("a", "Queue is full."), make("a", "Run the fix.", 1), make("a", "Office hours.", 2)]
    scores = {page[1].content: 0.2, page[2].content: 0.001}
    assert select("queue full", (page[0], 0.99), page=page, score=scores.__getitem__) == ["a-c0", "a-c1"]


def test_next_section_is_not_added_to_an_already_long_page():
    page = [make("a", "Queue is full."), make("a", "x" * MAX_PAGE_CHARS, 1), make("a", "Run the fix.", 2)]
    assert select("queue full", (page[0], 0.99), page=page, score=lambda _: 0.9) == ["a-c0", "a-c2"]


def test_following_sections_stop_at_the_end_of_the_page():
    store = InMemoryVectorStore(dimension=1)
    chunks = [make("a", "one"), make("a", "two", 1), make("b", "three")]
    store.add_documents(chunks, [[1.0]] * 3)
    assert [c.chunk_id for c in store.following(chunks[0], 2)] == ["a-c1"]
    assert store.following(chunks[1], 2) == []
