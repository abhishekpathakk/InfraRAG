"""Unit tests for the extractive answers, using synthetic runbook passages."""

import pytest

from src.generator import REFUSAL, ExtractiveProvider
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
    assert answer.count(FILLER.strip()) == 8  # nothing around it is cut


def test_nothing_to_quote_is_a_refusal():
    answer, cited = ask("queue full")
    assert answer == REFUSAL and cited == []
