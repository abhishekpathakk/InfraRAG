"""The saved index must hold exactly what the documents say today. Answers are quoted from the index, not from the files."""

import json
import re

import pytest

from src.chain import RAGChain
from src.config import settings
from src.embeddings import LocalFastEmbedProvider

INDEX = settings.CACHE_DIR / "local_bge_small"
MODEL_READS = 512  # tokens; BGE-small ignores the rest


@pytest.fixture(scope="module")
def saved() -> dict[str, dict]:
    return {chunk["chunk_id"]: chunk for chunk in json.loads((INDEX / "chunks.json").read_text(encoding="utf-8"))}


def test_index_matches_the_documents(saved):
    """Fails after an edit to a document, the chunker or its settings, until scripts/build_local_index.py has run."""
    fresh = {chunk.chunk_id: chunk.content for chunk in RAGChain(embedding_provider=LocalFastEmbedProvider()).cut_directory(settings.DATA_DIR)}
    changed = [name for name in fresh.keys() | saved.keys() if fresh.get(name) != saved.get(name, {}).get("content")]
    assert not changed, f"{len(changed)} passages differ, such as {sorted(changed)[:3]}"


def test_no_passage_is_longer_than_the_model_reads(saved):
    assert max(chunk["token_count"] for chunk in saved.values()) <= MODEL_READS


def test_documents_hold_no_website_tags():
    """The website fills them in. Left as they are, they broke commands such as `kubectl apply -f {{< github_file >}}/...`."""
    assert [str(page) for page in settings.DATA_DIR.rglob("*.md") if re.search(r"\{\{[<%]", page.read_text(encoding="utf-8"))] == []
