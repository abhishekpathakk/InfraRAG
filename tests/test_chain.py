"""Unit tests for RAG Chain orchestrator, citations, and groundedness."""

from src.chain import RAGChain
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


def test_fix_section_is_quoted_and_cited_only_when_switched_on(monkeypatch):
    from src.config import settings
    from src.reranker import BaseReranker

    class SymptomFirst(BaseReranker):
        def score(self, query, passages):
            return [0.99 if "queue is full" in p else 0.01 for p in passages]

    def section(n: int, title: str, text: str) -> DocumentChunk:
        return DocumentChunk(chunk_id=f"q.md-c{n}", source_file="q.md", path="data/q.md", section_title=title, content=text)

    provider, store = MockEmbeddingProvider(), InMemoryVectorStore()
    chunks = [section(0, "Symptoms", "The queue is full."), section(1, "Fix", "Run `drain --all`.")]
    store.add_documents(chunks, provider.embed_batch([c.content for c in chunks]))
    chain = RAGChain(provider, store, MockLLMProvider(), top_k=1, reranker=SymptomFirst())

    assert "drain" not in chain.answer_question("queue full").answer
    monkeypatch.setattr(settings, "SHOW_FIX_SECTION", True)
    response = chain.answer_question("queue full")
    assert "`drain --all`" in response.answer
    assert [c.chunk_id for c in response.citations] == ["q.md-c0", "q.md-c1"]
