"""Unit tests for RAG Chain orchestrator, citations, and groundedness."""

from src.chain import RAGChain
from src.chooser import Choice
from src.embeddings import MockEmbeddingProvider
from src.generator import MockLLMProvider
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
