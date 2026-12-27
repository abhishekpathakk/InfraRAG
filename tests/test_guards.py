"""Guards that an outside review broke on purpose without any test noticing."""

import json
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pytest

from src.chunker import MarkdownChunker
from src.lambda_handlers import ask
from src.models import DocumentChunk
from src.products import missing_products
from src.reranker import CrossEncoderReranker
from src.vector_store import BM25Index, InMemoryVectorStore


def _chunk(name: str, content: str, doc_type: str = "internal") -> DocumentChunk:
    return DocumentChunk(chunk_id=name, source_file=f"{name}.md", section_title="S", content=content, type=doc_type)


def _store() -> InMemoryVectorStore:
    store = InMemoryVectorStore(dimension=2)
    store.add_documents([_chunk("a", "disk pressure"), _chunk("b", "node eviction", "public")], [[1.0, 0.0], [0.0, 1.0]])
    return store


def _post(body: object, answer=None) -> tuple[int, dict]:
    chain = SimpleNamespace(vector_store=SimpleNamespace(chunks=[1]), answer_question=answer)
    with patch.object(ask, "get_cached_chain", return_value=chain), patch.dict("os.environ", {}, clear=True):
        result = ask.handler({"rawPath": "/ask", "body": json.dumps(body)}, None)
    return result["statusCode"], json.loads(result["body"])


def test_reranker_with_the_wrong_hash_is_rejected(tmp_path):
    (tmp_path / "model.onnx").write_bytes(b"tampered")
    reranker = CrossEncoderReranker.__new__(CrossEncoderReranker)
    reranker._model = SimpleNamespace(model=SimpleNamespace(_model_dir=tmp_path))
    with pytest.raises(RuntimeError, match="integrity violation"):
        reranker._verify("0" * 64)


def test_reranker_checks_the_hash_when_it_loads(tmp_path):
    (tmp_path / "model.onnx").write_bytes(b"tampered")
    fake = SimpleNamespace(model=SimpleNamespace(_model_dir=tmp_path))
    with patch("fastembed.rerank.cross_encoder.TextCrossEncoder", return_value=fake):
        with pytest.raises(RuntimeError, match="integrity violation"):
            CrossEncoderReranker(expected_sha256="0" * 64)


def test_pickled_vectors_are_not_loaded(tmp_path):
    _store().save_local(tmp_path)
    np.save(tmp_path / "vectors.npy", np.array([{"a": 1}, {"b": 2}], dtype=object), allow_pickle=True)
    with pytest.raises(ValueError, match="allow_pickle"):
        InMemoryVectorStore(dimension=2).load_local(tmp_path)


def test_index_of_another_dimension_is_rejected(tmp_path):
    _store().save_local(tmp_path)
    with pytest.raises(ValueError, match="dimension mismatch"):
        InMemoryVectorStore(dimension=3).load_local(tmp_path)


def test_vector_search_ranks_first_what_keywords_cannot_find():
    ranked = _store().similarity_search([0.0, 1.0], top_k=2, query_text="unrelated words")
    assert ranked[0][0].chunk_id == "b"


def test_rare_words_count_more_than_common_ones():
    index = BM25Index()
    index.index_documents(["pod restart", "pod restart", "pod restart", "pod etcd"])
    scores = dict(index.search("etcd restart"))
    assert scores[3] > 2 * scores[0]


def test_type_filter_limits_the_search_and_reaches_the_chain():
    ranked = _store().similarity_search([1.0, 0.0], top_k=2, type_filter="public")
    assert [chunk.chunk_id for chunk, _ in ranked] == ["b"]

    seen = []
    _post({"question": "disk full", "type_filter": "Public"}, lambda q, type_filter: seen.append(type_filter))
    assert seen == ["public"]


@pytest.mark.parametrize("body", [
    {"question": "disk full", "type_filter": "secret"},
    {"question": ["disk full"]},
    {"question": 137},
    {"question": "disk \ud800 full"},
    {"question": "   "},
])
def test_bad_requests_get_a_400(body):
    assert _post(body)[0] == 400


def test_internal_errors_are_not_shown_to_the_caller():
    def fail(*args, **kwargs):
        raise RuntimeError("secret path /var/task/x")

    status, body = _post({"question": "disk full"}, fail)
    assert status == 500
    assert "secret path" not in json.dumps(body)


def test_split_text_repeats_the_last_paragraph_in_the_next_chunk():
    paragraphs = "\n\n".join(f"Paragraph {i} explains one step of the fix." for i in range(200))
    chunks = MarkdownChunker().chunk_text(f"# Title\n\n{paragraphs}\n", source_file="x.md")
    assert len(chunks) > 1
    assert chunks[0].content.strip().split("\n\n")[-1] in chunks[1].content


@pytest.mark.parametrize(("question", "passage", "missing"), [
    ("how do I drain a docker swarm node", "kubectl drain <node>", {"swarm"}),
    ("increase Cloud SQL storage", "aws rds modify-db-instance", {"cloud sql"}),
    ("postgresql is out of disk", "Postgres disk is full", set()),
    ("vault is sealed", "docs/vault.md Unseal the pods", set()),
    ("upgrade an EKS control plane", "gcloud container clusters upgrade on GKE", {"eks"}),
    ("EKS ingress returns 504", "Raise the nginx proxy timeout", set()),
    ("a pod keeps restarting", "kubectl describe pod", set()),
    ("increase storage of an Aurora cluster", "RDS only. Aurora stores data differently and is not covered here.", {"aurora"}),
    ("drain a Talos node", "kubectl drain <node>", set()),  # Talos is Kubernetes, so general steps may answer
    ("upgrade a k3s cluster", "gcloud container clusters upgrade on GKE", {"k3s"}),
    ("Kueue job is pending", "The queue is full", {"kueue"}),
    ("Postgres WAL receiver won't start", "select status from pg_stat_wal_receiver;", set()),
    ("postgres has no leader", "Check the Patroni cluster", set()),
    ("postgres on Aurora is slow", "Run gitlab-psql on the Patroni leader", {"aurora"}),
    ("postgres is down", "Restart the MySQL server", {"postgres"}),
])
def test_missing_products(question, passage, missing):
    assert missing_products(question, [passage]) == missing
