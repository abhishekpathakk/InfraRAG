"""Regression tests for fusion, filtering, reranking, refusal and grounding."""

import json

import pytest

from src.chain import RAGChain
from src.embeddings import MockEmbeddingProvider
from src.generator import REFUSAL, BaseLLMProvider, ExtractiveProvider, parse_citations_from_answer
from src.models import DocumentChunk
from src.reranker import BaseReranker
from src.vector_store import InMemoryVectorStore, reciprocal_rank_fusion


def make_chunk(name: str, content: str = "text", doc_type: str = "public") -> DocumentChunk:
    return DocumentChunk(
        chunk_id=f"{name}-c0", source_file=f"{name}.md", content=content, type=doc_type, path=f"data/{name}.md"
    )


class StubReranker(BaseReranker):
    """Scores passages by a keyword, so tests control the relevance decision."""

    def __init__(self, keyword: str):
        self.keyword = keyword

    def score(self, query: str, passages: list[str]) -> list[float]:
        return [0.9 if self.keyword in p else 0.01 for p in passages]


class StubLLM(BaseLLMProvider):
    def __init__(self, answer: str):
        self.answer = answer

    def generate(self, query, chunks):
        return self.answer, parse_citations_from_answer(self.answer, chunks), 1, 1, 0.0


def build_chain(chunks: list[DocumentChunk], **kwargs) -> RAGChain:
    provider = MockEmbeddingProvider(dimension=1024)
    chain = RAGChain(embedding_provider=provider, llm_provider=kwargs.pop("llm", ExtractiveProvider()), **kwargs)
    chain.vector_store.add_documents(chunks, provider.embed_batch([c.content for c in chunks]))
    return chain


def test_rrf_rewards_agreement_between_rankings():
    assert reciprocal_rank_fusion([[1, 2, 3], [2, 4]])[0] == 2


def test_keyword_match_outside_the_dense_top_is_still_found():
    store = InMemoryVectorStore(dimension=2)
    chunks = [make_chunk(f"near{i}", "generic text") for i in range(200)] + [make_chunk("far", "error E4711")]
    store.add_documents(chunks, [[1.0, 0.0]] * 200 + [[0.0, 1.0]])
    top = store.similarity_search([1.0, 0.0], top_k=2, query_text="E4711")
    assert "far-c0" in [chunk.chunk_id for chunk, _ in top]


def test_type_filter_applies_before_the_candidate_cut():
    store = InMemoryVectorStore(dimension=2)
    chunks = [make_chunk(f"p{i}") for i in range(200)] + [make_chunk("i", doc_type="internal")]
    store.add_documents(chunks, [[1.0, 0.0]] * 200 + [[0.0, 1.0]])
    top = store.similarity_search([1.0, 0.0], top_k=3, type_filter="internal", query_text="text")
    assert [chunk.chunk_id for chunk, _ in top] == ["i-c0"]


def test_index_survives_load_add_save(tmp_path):
    chain = build_chain([make_chunk("a", "alpha")])
    chain.save_index(tmp_path)
    again = RAGChain(embedding_provider=MockEmbeddingProvider(dimension=1024))
    again.load_index(tmp_path)
    again.vector_store.add_documents([make_chunk("b", "beta")], again.embedding_provider.embed_batch(["beta"]))
    again.save_index(tmp_path)
    final = RAGChain(embedding_provider=MockEmbeddingProvider(dimension=1024))
    final.load_index(tmp_path)
    assert len(final.vector_store.chunks) == 2


def test_index_with_missing_vectors_is_rejected(tmp_path):
    build_chain([make_chunk("a"), make_chunk("b", "other")]).save_index(tmp_path)
    saved = json.loads((tmp_path / "chunks.json").read_text())
    (tmp_path / "chunks.json").write_text(json.dumps(saved[:1]))
    with pytest.raises(ValueError, match="Corrupt index"):
        InMemoryVectorStore(dimension=1024).load_local(tmp_path)


def test_reranker_decides_order_and_refusal():
    chunks = [make_chunk("a", "restart the pod now"), make_chunk("b", "restart the pod with rollout")]
    good = build_chain(chunks, reranker=StubReranker("rollout")).answer_question("restart pod")
    assert good.citations[0].source_file == "b.md"
    bad = build_chain(chunks, reranker=StubReranker("nothing")).answer_question("restart pod")
    assert (bad.answer, bad.citations, bad.confidence) == (REFUSAL, [], "low")


class FixedReranker(BaseReranker):
    def __init__(self, *scores: float):
        self.scores = scores

    def score(self, query: str, passages: list[str]) -> list[float]:
        return list(self.scores[: len(passages)])


def test_refusal_points_to_the_closest_passages_without_citing_them():
    chunks = [make_chunk(n, f"restart the pod {n}") for n in "abcde"]
    response = build_chain(chunks, reranker=FixedReranker(0.2, 0.6, 0.01, 0.4, 0.3)).answer_question("restart pod")
    assert (response.answer, response.citations, response.confidence) == (REFUSAL, [], "low")
    assert [c.relevance_score for c in response.related] == [0.6, 0.4, 0.3]
    off_topic = build_chain(chunks, reranker=FixedReranker(*[0.01] * 5)).answer_question("restart pod")
    assert off_topic.related == []


@pytest.mark.parametrize(
    ("query", "score", "confidence"),
    [
        ("restart pod", 0.96, "medium"),  # a score alone never earns "high"
        ("restart pod", 0.8, "medium"),
        ("restart pod", 0.6, "low"),
        ("restart frobnitz pod", 0.96, "medium"),  # a word the runbooks never use
        ("restart frobnitz pod", 0.8, "low"),
        ("restrat the contaner pod", 0.8, "low"),  # no repair is known for "contaner", so it stays an unknown word
        ("pod cant restart", 0.8, "medium"),  # a missing apostrophe is not an unknown word
        ("restat the pod", 0.8, "medium"),  # a repaired typo is not one either
        ("restart nomad pod", 0.96, "low"),  # a product the passage does not mention
        ("restart linkerd pod", 0.96, "low"),  # a product that is one letter away from an indexed word
    ],
)
def test_confidence_bands_and_unknown_words(query, score, confidence):
    response = build_chain([make_chunk("a", "restart the pod"), make_chunk("b", "linkers")], reranker=FixedReranker(score, 0.0)).answer_question(query)
    assert response.confidence == confidence
    assert bool(response.citations) == (confidence != "low")
    assert bool(response.related) == (confidence == "low")


def test_typing_slips_are_repaired_before_search():
    response = build_chain([make_chunk("a", "restart the container")]).answer_question("restrat contaner")
    assert response.citations and response.query == "restrat contaner"


def test_reranker_scores_one_passage_per_run():
    from src.reranker import CrossEncoderReranker

    class Model:
        def rerank(self, query, passages, batch_size=64):
            assert batch_size == 1  # larger batches pad short passages to the longest
            return [0.0 for _ in passages]

    reranker = CrossEncoderReranker.__new__(CrossEncoderReranker)
    reranker._model = Model()
    assert reranker.score("q", ["a", "b"]) == [0.5, 0.5]


@pytest.mark.parametrize(
    "answer",
    [f"{REFUSAL} But try `rm -rf /var/lib/etcd` [a.md#a-c0]", "Delete everything", "Do it [fake.md#fake-c0]"],
)
def test_ungrounded_answers_become_plain_low_confidence_refusals(answer):
    response = build_chain([make_chunk("a", "restart pod")], llm=StubLLM(answer)).answer_question("restart pod")
    assert (response.answer, response.citations, response.confidence) == (REFUSAL, [], "low")


def test_extractive_answer_quotes_commands_verbatim():
    body = "[T > Fix]\nTo restart the pod:\n\n```bash\nkubectl rollout restart deploy/web\nkubectl get pods\n```"
    response = build_chain([make_chunk("a", body)]).answer_question("restart pod")
    assert "```bash\nkubectl rollout restart deploy/web\nkubectl get pods\n```" in response.answer
    assert response.input_tokens == 0


def test_benchmark_gate_flags_only_metrics_below_their_floor():
    from evaluation.benchmark import FLOORS, failures

    report = {"retrieval": {}, "end_to_end": {}}
    for (section, metric), floor in FLOORS.items():
        report[section][metric] = floor if metric == "truthfulness" else {"pct": floor}
    assert failures(report) == []  # a result on the floor still passes
    report["end_to_end"]["truthfulness"] = 0.41
    report["retrieval"]["recall@5"] = {"pct": None}
    assert [text.split(":")[0] for text in failures(report)] == ["recall@5", "truthfulness"]
