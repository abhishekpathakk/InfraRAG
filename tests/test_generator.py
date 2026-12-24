"""Unit tests for the extractive answers, using synthetic runbook passages."""

import pytest

from src.generator import OMITTED, REFUSAL, ExtractiveProvider
from src.models import DocumentChunk

FILLER = "Background sentence about the billing service that nobody needs at three in the morning. " * 6


def make(chunk_id: str, content: str) -> DocumentChunk:
    source_file = chunk_id.rsplit("-c", 1)[0].split("/")[-1]
    return DocumentChunk(chunk_id=chunk_id, source_file=source_file, section_title="Section", content=content)


def ask(query: str, *chunks: tuple[DocumentChunk, float]):
    answer, citations, *_ = ExtractiveProvider().generate(query, list(chunks))
    return answer, [c.chunk_id for c in citations]


def test_answer_names_the_document_and_section_of_each_passage():
    chunk = make("a/queue.md-c0", "[Queue Runbook > Error 4711 (Queue Full) {#queue-full}]\nThe queue rejects new messages.")
    answer, cited = ask("which error means the queue is full", (chunk, 0.9))
    assert answer.startswith("**Queue Runbook > Error 4711 (Queue Full)**")
    assert cited == ["a/queue.md-c0"]


def test_passage_starting_with_a_link_keeps_its_first_line():
    chunk = make("a/queue.md-c0", "[Queue guide](https://example.com) explains the queue.\nDrain the queue first.")
    answer, _ = ask("drain queue", (chunk, 0.9))
    assert "[Queue guide](https://example.com) explains the queue." in answer


def test_fix_after_long_sample_output_is_not_cut_from_the_best_passage():
    output = "```\n" + "queue broker failed upgrade\n" * 20 + "```"
    fix = "1. Delete the stuck lock: `queuectl unlock --force`\n" + "   * Check the namespace before you delete it\n" * 9
    chunk = make("a/queue.md-c0", f"[Queue > Remediation]\nExample of a failed queue upgrade\n\n{output}\n\n{fix}")
    answer, _ = ask("queue upgrade failed", (chunk, 0.9))
    assert "`queuectl unlock --force`" in answer
    assert OMITTED not in answer


def test_best_passage_comes_first_and_gets_the_length_budget():
    body = "\n\n".join(f"Queue fact {i}. {FILLER}" for i in range(2))
    chunks = [(make(f"a/doc{i}.md-c0", f"[Doc {i} > S]\nPage {i}.\n\n{body}"), score) for i, score in enumerate((0.8, 0.99, 0.9))]
    answer, _ = ask("queue fact", *chunks)
    first, second, third = answer.split("**Doc ")[1:]
    assert [first[0], second[0], third[0]] == ["1", "2", "0"]
    assert OMITTED not in first
    assert OMITTED in third
    assert len(answer) < sum(len(chunk.content) for chunk, _ in chunks)


def test_weak_passages_are_dropped_relative_to_the_best():
    strong, close, weak = (make(f"a/{n}.md-c0", f"[{n} > S]\nThe queue is full on {n}.") for n in ("one", "two", "three"))
    _, cited = ask("queue full", (strong, 0.98), (close, 0.8), (weak, 0.2))
    assert cited == ["a/one.md-c0", "a/two.md-c0"]


@pytest.mark.parametrize("score", [0.0, -1.5])
def test_non_positive_scores_do_not_turn_an_answer_into_a_refusal(score):
    answer, cited = ask("queue full", (make("a/q.md-c0", "[Q > S]\nThe queue is full."), score))
    assert answer != REFUSAL and cited == ["a/q.md-c0"]


def test_repeated_passage_is_shown_once_but_a_different_path_is_kept():
    text = "Kubelet logs are here:\n\n`/host/var/log/kubelet.log`"
    first = make("a/one.md-c0", f"[One > Logs]\n{text}")
    copy = make("a/copy.md-c0", f"[Copy > Logs]\n{text}")
    other = make("a/two.md-c0", "[Two > Logs]\nKubelet logs are here:\n\n`/var/log/kubelet.log`")
    _, cited = ask("kubelet logs", (first, 0.99), (copy, 0.98), (other, 0.97))
    assert cited == ["a/one.md-c0", "a/two.md-c0"]


@pytest.mark.parametrize(
    "code",
    [
        "```yaml\nqueue:\n  size: 5\n\n  retries: 3\n```",
        "{{< text yaml >}}\nqueue:\n  size: 5\n\n  retries: 3\n{{< /text >}}",
        "{{< highlight yaml >}}\nqueue:\n  size: 5\n\n  retries: 3\n{{< /highlight >}}",
    ],
)
def test_code_with_blank_lines_is_quoted_whole_with_its_lead_in(code):
    padding = "\n\n".join([FILLER] * 4)
    chunk = make("a/q.md-c0", f"[Q > S]\n{padding}\n\n- **Fix the queue size:**\n\n{code}\n\n{padding}")
    answer, _ = ask("queue size", (chunk, 0.9))
    assert f"- **Fix the queue size:**\n\n{code}" in answer
    assert answer.count(OMITTED) == 2


def test_unrelated_passages_are_refused():
    answer, cited = ask("bake a chocolate cake", (make("a/q.md-c0", "[Q > S]\nThe queue is full."), 0.9))
    assert answer == REFUSAL and cited == []
