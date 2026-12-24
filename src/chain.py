"""
RAG Orchestration Chain for InfraRAG.

Coordinates the complete lifecycle:
- Ingestion: Documents -> Chunker -> Embeddings -> FAISS Vector Store -> S3/Disk
- Query: User Question -> Embedding -> Vector Search -> Grounded LLM Prompt -> Answer + Citations
- Observability: Latency, token metrics, and cost calculation
"""

import logging
import time
from pathlib import Path

from src.chunker import MarkdownChunker, dedupe_chunks
from src.config import settings
from src.embeddings import BaseEmbeddingProvider, MockEmbeddingProvider, get_embedding_provider
from src.generator import REFUSAL, BaseLLMProvider, get_llm_provider
from src.models import DocumentChunk, RAGResponse
from src.reranker import BaseReranker, get_reranker
from src.retriever import Retriever
from src.vector_store import BaseVectorStore, FAISSVectorStore

logger = logging.getLogger(__name__)


class RAGChain:
    """End-to-end RAG orchestrator."""

    def __init__(
        self,
        embedding_provider: BaseEmbeddingProvider | None = None,
        vector_store: BaseVectorStore | None = None,
        llm_provider: BaseLLMProvider | None = None,
        chunk_size: int = settings.CHUNK_SIZE,
        chunk_overlap: int = settings.CHUNK_OVERLAP,
        top_k: int = settings.TOP_K,
        min_relevance_threshold: float | None = None,
        reranker: BaseReranker | None = None,
    ):
        self.embedding_provider = embedding_provider or get_embedding_provider()
        self.vector_store = vector_store or FAISSVectorStore(dimension=self.embedding_provider.dimension)
        self.llm_provider = llm_provider or get_llm_provider()
        self.chunker = MarkdownChunker(
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            token_counter=self.embedding_provider.count_tokens,
        )
        if min_relevance_threshold is None:
            min_relevance_threshold = settings.RERANK_THRESHOLD if reranker else settings.MIN_RELEVANCE_THRESHOLD
        self.min_relevance_threshold = min_relevance_threshold
        self.retriever = Retriever(
            vector_store=self.vector_store,
            embedding_provider=self.embedding_provider,
            top_k=top_k,
            min_relevance_threshold=self.min_relevance_threshold,
            reranker=reranker,
            rerank_candidates=settings.RERANK_CANDIDATES,
        )

    def load_index(self, directory: Path | str) -> None:
        """Loads a saved index, rejecting one built with a different embedding model."""
        self.vector_store.load_local(directory, expected_model_id=self.embedding_provider.model_id)

    def save_index(self, directory: Path | str) -> None:
        self.vector_store.save_local(directory, embedding_model_id=self.embedding_provider.model_id)

    def ingest_directory(
        self,
        runbook_dir: Path | str,
        recursive: bool = True,
        source: str | None = None,
        doc_type: str | None = None,
    ) -> int:
        """
        Reads all Markdown files in directory (optionally recursive), chunks them,
        embeds them, and indexes them into the vector store.
        Returns total number of chunks indexed.
        """
        start = time.perf_counter()
        dir_path = Path(runbook_dir)
        if not dir_path.exists():
            logger.warning(f"Directory not found: {dir_path}")
            return 0

        pattern = "**/*.md" if recursive else "*.md"
        md_files = sorted(f for f in dir_path.glob(pattern) if f.is_file() and not f.name.startswith("."))
        if not md_files:
            logger.warning(f"No .md files found in {dir_path}")
            return 0

        all_chunks: list[DocumentChunk] = []
        for file_path in md_files:
            chunks = self.chunker.chunk_markdown_file(
                file_path=file_path,
                source=source,
                doc_type=doc_type,
            )
            all_chunks.extend(chunks)
        all_chunks = dedupe_chunks(all_chunks)

        logger.info(f"Generated {len(all_chunks)} chunks from {len(md_files)} documents in {dir_path}.")

        # Batch embed chunks
        contents = [c.content for c in all_chunks]
        embeddings = self.embedding_provider.embed_batch(contents)

        # Store in vector store
        self.vector_store.add_documents(all_chunks, embeddings)
        elapsed = (time.perf_counter() - start) * 1000.0
        logger.info(f"Indexed {len(all_chunks)} chunks in {elapsed:.2f}ms.")

        return len(all_chunks)

    def answer_question(
        self,
        query: str,
        type_filter: str | None = None,
        hybrid: bool = True,
    ) -> RAGResponse:
        """
        Executes end-to-end query answering with grounded citations, optional type filtering, and observability metrics.
        """
        total_start = time.perf_counter()

        # 1. Retrieve relevant chunks with optional type filter
        matched_chunks, retrieval_latency_ms = self.retriever.retrieve(
            query=query,
            type_filter=type_filter,
            hybrid=hybrid,
        )

        # 2. Check relevance threshold: short-circuit before LLM generation if below threshold
        min_threshold = self.min_relevance_threshold
        if not matched_chunks or max(score for _, score in matched_chunks) < min_threshold:
            total_latency_ms = (time.perf_counter() - total_start) * 1000.0
            return RAGResponse(
                query=query,
                answer=REFUSAL,
                citations=[],
                confidence="low",
                retrieved_chunks=[c for c, _ in matched_chunks],
                latency_ms=round(total_latency_ms, 2),
                retrieval_latency_ms=round(retrieval_latency_ms, 2),
                generation_latency_ms=0.0,
                input_tokens=0,
                output_tokens=0,
                estimated_cost_usd=0.0,
            )

        # 3. Generate grounded answer via LLM
        answer_text, citations, in_tokens, out_tokens, gen_latency_ms = self.llm_provider.generate(
            query=query, chunks=matched_chunks
        )

        # An answer that refuses, or cites nothing that was retrieved, is returned as a plain
        # refusal. This also drops any advice a model appends after "I don't know".
        if REFUSAL.rstrip(".") in answer_text or not citations:
            answer_text, citations, confidence = REFUSAL, [], "low"
        else:
            confidence = "high"

        total_latency_ms = (time.perf_counter() - total_start) * 1000.0

        # 4. Calculate cost from model pricing registry
        estimated_cost = 0.0
        if not settings.USE_MOCK_BEDROCK:
            embed_pricing = settings.BEDROCK_PRICING.get(
                settings.BEDROCK_EMBEDDING_MODEL_ID,
                {"input_per_1k": 0.00002, "output_per_1k": 0.0},
            )
            llm_pricing = settings.BEDROCK_PRICING.get(
                settings.BEDROCK_LLM_MODEL_ID,
                {"input_per_1k": 0.000035, "output_per_1k": 0.00014},
            )
            query_tokens = len(query.split()) * 1.3
            embed_cost = (query_tokens / 1000.0) * embed_pricing["input_per_1k"]
            gen_cost = (
                ((in_tokens / 1000.0) * llm_pricing["input_per_1k"])
                + ((out_tokens / 1000.0) * llm_pricing["output_per_1k"])
            )
            estimated_cost = embed_cost + gen_cost

        return RAGResponse(
            query=query,
            answer=answer_text,
            citations=citations,
            confidence=confidence,
            retrieved_chunks=[c for c, _ in matched_chunks],
            latency_ms=round(total_latency_ms, 2),
            retrieval_latency_ms=round(retrieval_latency_ms, 2),
            generation_latency_ms=round(gen_latency_ms, 2),
            input_tokens=in_tokens,
            output_tokens=out_tokens,
            estimated_cost_usd=round(estimated_cost, 6),
        )


def create_chain() -> RAGChain:
    """Builds the chain every entry point ships: configured providers plus the reranker.

    Mock embeddings are for offline unit tests, so they run without the reranker model.
    """
    provider = get_embedding_provider()
    reranker = None if isinstance(provider, MockEmbeddingProvider) else get_reranker()
    return RAGChain(embedding_provider=provider, reranker=reranker)
