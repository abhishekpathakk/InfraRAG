"""Unit tests for RAG Chain orchestrator, citations, and groundedness."""

import pytest

from src.chain import RAGChain
from src.chooser import Choice
from src.embeddings import MockEmbeddingProvider
from src.generator import MockLLMProvider, names_topic
from src.models import DocumentChunk
from src.vector_store import InMemoryVectorStore


def test_rag_chain_grounded_answer():
    provider = MockEmbeddingProvider()
    store = InMemoryVectorStore()
    llm = MockLLMProvider()

    chain = RAGChain(embedding_provider=provider, vector_store=store, llm_provider=llm)

    # Ingest synthetic chunks
    chunk = DocumentChunk(
        chunk_id="oom-c0",
        source_file="kubernetes_oom_killed.md",
        section_title="Exit Code 137",
        content="Container terminated with Exit Code 137 due to OOMKilled cgroup limits",
    )
    store.add_documents([chunk], provider.embed_batch([chunk.content]))

    response = chain.answer_question("What causes Exit Code 137?")
    assert "Exit Code 137" in response.answer or "OOMKilled" in response.answer
    assert len(response.citations) > 0
    assert response.citations[0].source_file == "kubernetes_oom_killed.md"
    # Cosine scores are not calibrated, so only the reranker can earn "high"
    assert response.confidence == "medium"


def test_rag_chain_ungrounded_fallback():
    provider = MockEmbeddingProvider()
    store = InMemoryVectorStore()
    llm = MockLLMProvider()

    chain = RAGChain(embedding_provider=provider, vector_store=store, llm_provider=llm)

    # Test an out-of-domain question that is not in any runbook
    response = chain.answer_question("What is the recipe to bake a chocolate cake?")
    assert "I don't know based on the provided runbooks." in response.answer


def test_citation_path_sanitization_prevents_host_leak():
    """Verify that citations never leak absolute host paths and are normalized to data/."""
    from src.models import Citation

    # Raw host absolute path
    c = Citation(
        source_file="kubernetes_oom_killed.md",
        section_title="Exit Code 137",
        chunk_id="oom-c0",
        path="/Users/developer/Desktop/secret_workstation/data/internal/kubernetes_oom_killed.md",
    )
    assert c.path == "data/internal/kubernetes_oom_killed.md"
    assert "/Users/" not in c.path


def test_one_word_topic_is_never_high_confidence():
    from src.reranker import BaseReranker

    class Certain(BaseReranker):
        def score(self, query, passages):
            return [1.0] * len(passages)

    class AlwaysComplete:
        def choose(self, question, passages):
            return Choice([0], complete=True)

    provider, store = MockEmbeddingProvider(), InMemoryVectorStore()
    chunk = DocumentChunk(chunk_id="a-c0", source_file="a.md", content="Drain the k8s node before an upgrade.")
    store.add_documents([chunk], provider.embed_batch([chunk.content]))
    chain = RAGChain(provider, store, MockLLMProvider(), reranker=Certain(), chooser=AlwaysComplete())

    assert chain.answer_question("k8s").confidence == "medium"
    assert chain.answer_question("what is k8s?").confidence == "medium"
    assert chain.answer_question("drain k8s node").confidence == "high"


def test_k8s_is_searched_as_kubernetes():
    from src.reranker import BaseReranker

    class Recorder(BaseReranker):
        queries: list[str] = []

        def score(self, query, passages):
            self.queries.append(query)
            return [1.0] * len(passages)

    provider, store = MockEmbeddingProvider(), InMemoryVectorStore()
    chunk = DocumentChunk(chunk_id="a-c0", source_file="a.md", content="Drain the kubernetes node, see k8s-ops.")
    store.add_documents([chunk], provider.embed_batch([chunk.content]))
    response = RAGChain(provider, store, MockLLMProvider(), reranker=Recorder()).answer_question("drain a K8s node")

    assert Recorder.queries == ["drain a kubernetes node"]
    assert response.query == "drain a K8s node"  # the reader's own words are reported back


@pytest.mark.parametrize(
    ("query", "content", "named"),
    [
        ("prd", "Start the traffic:\n\n```\n./run-bench.sh -e prd -t plan.jmx\n```\n", False),
        ("prd", "The prd cluster has 3 nodes.", True),
        ("prd", "The sprdx tool.", False),
        ("deployments", "A Deployment keeps pods running.", True),
        ("kubernetes", "Drain the k8s node.", True),
        ("OOMKilled", "The status is `OOMKilled`.", True),
        ("s3", "Use s3cmd to copy.", False),
    ],
)
def test_a_bare_word_needs_a_passage_that_names_it_outside_commands(query, content, named):
    assert names_topic(query, DocumentChunk(chunk_id="a-c0", source_file="a.md", content=content)) is named


@pytest.mark.parametrize(
    ("typed", "sent"),
    [
        ("docker", "What is docker, and if it is an error, how is it fixed?"),
        ("k8s?", "What is kubernetes, and if it is an error, how is it fixed?"),
        ("what is docker", "what is docker"),
        ("drain docker node", "drain docker node"),
    ],
)
def test_a_bare_word_reaches_the_model_as_a_question(typed, sent):
    """`docker` alone was refused, because no page answers a question that is not there."""
    from src.reranker import BaseReranker

    class Certain(BaseReranker):
        def score(self, query, passages):
            return [1.0] * len(passages)

    class Recorder:
        def choose(self, question, passages):
            self.question, self.passages = question, passages
            return Choice([0])

    provider, store = MockEmbeddingProvider(), InMemoryVectorStore()
    texts = ["Docker and Kubernetes run containers.", "Prune:\n\n```\ndocker prune; kubernetes drain\n```\n"]
    chunks = [DocumentChunk(chunk_id=f"a-c{i}", source_file="a.md", content=text) for i, text in enumerate(texts)]
    store.add_documents(chunks, provider.embed_batch(texts))
    chooser = Recorder()
    response = RAGChain(provider, store, MockLLMProvider(), reranker=Certain(), chooser=chooser).answer_question(typed)
    assert (chooser.question, response.query) == (sent, typed)
    assert len(chooser.passages) == (2 if typed == "drain docker node" else 1)  # the commands alone do not count
