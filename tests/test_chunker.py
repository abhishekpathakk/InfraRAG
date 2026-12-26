"""Unit tests for Document Chunker."""

import pytest
from pathlib import Path
from src.chunker import MarkdownChunker, dedupe_chunks
from src.models import DocumentChunk


@pytest.fixture
def chunker():
    return MarkdownChunker(chunk_size=50, chunk_overlap=10)


def test_chunker_initialization_invalid():
    with pytest.raises(ValueError):
        MarkdownChunker(chunk_size=100, chunk_overlap=100)
    with pytest.raises(ValueError):
        MarkdownChunker(chunk_size=50, chunk_overlap=80)


def test_chunk_text_sections(chunker):
    text = """# Header 1
This is the first paragraph under header one. It describes Kubernetes pod crashes.

## Subsection 1.1
This is a subsection with remediation steps for crashloop backoff. Run kubectl logs.
"""
    chunks = chunker.chunk_text(text, source_file="test_doc.md")
    assert len(chunks) >= 2
    assert all(isinstance(c, DocumentChunk) for c in chunks)
    assert chunks[0].source_file == "test_doc.md"
    assert "Header 1" in chunks[0].section_title or "Subsection" in chunks[0].section_title
    assert chunks[0].token_count > 0


def test_chunk_real_runbook(chunker):
    runbook_path = Path("data/internal/kubernetes_oom_killed.md")
    if runbook_path.exists():
        chunks = chunker.chunk_markdown_file(runbook_path)
        assert len(chunks) > 0
        assert chunks[0].source_file == "kubernetes_oom_killed.md"
        assert any("OOMKilled" in c.content for c in chunks)
        assert chunks[0].source == "kubernetes"
        assert chunks[0].type == "internal"


FENCED = """---
title: Disk Cleanup
---
## Steps
Run this:

```bash
# list images first
docker images
docker system df
```
"""


def test_code_fences_survive_verbatim_and_comments_are_not_headings():
    chunks = MarkdownChunker().chunk_text(FENCED, source_file="disk.md")
    assert len(chunks) == 1
    assert chunks[0].section_title == "Steps"
    assert chunks[0].content.startswith("[Disk Cleanup > Steps]\n")
    assert "```bash\n# list images first\ndocker images\ndocker system df\n```" in chunks[0].content


@pytest.mark.parametrize("marks", ["```sudo iotop -P```\n\n```\n# iostat 1 3\n```", "```sh\nls\n\n```sh\n# iostat 1 3\n```"])
def test_odd_code_marks_do_not_turn_the_rest_of_a_page_inside_out(marks):
    """Three backticks around one line are code inside a text, and a mark with a language never ends a block."""
    chunks = MarkdownChunker().chunk_text(f"# Disk\n\n{marks}\n\n## Next\n\nText\n", source_file="disk.md")
    assert [c.section_title for c in chunks] == ["Disk", "Next"]


def test_no_chunk_exceeds_the_token_budget_and_no_text_is_lost():
    code = "\n".join(f"kubectl get pod web-{i} -n production" for i in range(200))
    text = f"# Big\n\n```bash\n{code}\n```\n\n" + "word " * 2000
    chunker = MarkdownChunker(chunk_size=200, chunk_overlap=20)
    chunks = chunker.chunk_text(text, source_file="big.md")
    assert max(chunker.count_tokens(c.content) for c in chunks) <= 200
    joined = "\n".join(c.content for c in chunks)
    assert all(f"web-{i} " in joined for i in range(200))
    assert joined.count("word") == 2000
    assert all(c.content.count("```") % 2 == 0 for c in chunks)


def test_chunk_ids_differ_for_files_with_the_same_name():
    chunker = MarkdownChunker()
    first = chunker.chunk_text("text", "index.md", path="data/public/istio/a/index.md")
    second = chunker.chunk_text("text", "index.md", path="data/public/istio/b/index.md")
    assert first[0].chunk_id != second[0].chunk_id


def test_dedupe_keeps_copies_in_different_types():
    make = MarkdownChunker().chunk_text
    public = make("same", "a.md", path="data/public/a.md", doc_type="public")
    copy = make("same", "b.md", path="data/public/b.md", doc_type="public")
    internal = make("same", "c.md", path="data/internal/c.md", doc_type="internal")
    assert dedupe_chunks(public + copy + internal) == public + internal
