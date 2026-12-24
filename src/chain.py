"""
RAG Orchestration Chain for InfraRAG.

Coordinates the complete lifecycle:
- Ingestion: Documents -> Chunker -> Embeddings -> vector store -> S3/Disk
- Query: User Question -> Embedding -> Vector Search -> Grounded LLM Prompt -> Answer + Citations
- Observability: Latency, token metrics, and cost calculation
"""

import logging
import time
from pathlib import Path
from typing import Literal

from src.chunker import MarkdownChunker, dedupe_chunks
from src.config import settings
from src.embeddings import BaseEmbeddingProvider, MockEmbeddingProvider, get_embedding_provider
from src.generator import REFUSAL, BaseLLMProvider, ExtractiveProvider, get_llm_provider, parse_citations_from_answer
from src.models import Citation, DocumentChunk, RAGResponse
from src.reranker import BaseReranker, get_reranker
from src.retriever import Retriever
from src.vector_store import BaseVectorStore, InMemoryVectorStore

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
        self.vector_store = vector_store or InMemoryVectorStore(dimension=self.embedding_provider.dimension)
        self.llm_provider = llm_provider or get_llm_provider()
        self.chunker = MarkdownChunker(
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            token_counter=self.embedding_provider.count_tokens,
        )
        if min_relevance_threshold is None:
            min_relevance_threshold = settings.RERANK_THRESHOLD if reranker else settings.MIN_RELEVANCE_THRESHOLD
        self.min_relevance_threshold = min_relevance_threshold
        self.reranker = reranker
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

    def _related(self, matches: list[tuple[DocumentChunk, float]]) -> list[Citation]:
        """The closest passages to show with a refusal, best first."""
        floor = settings.RELATED_THRESHOLD if self.reranker else self.min_relevance_threshold
        return [
            Citation(
                source_file=chunk.source_file,
                section_title=chunk.section_title,
                chunk_id=chunk.chunk_id,
                relevance_score=score,
                source=chunk.source,
                path=chunk.path,
                type=chunk.type,
            )
            for chunk, score in matches[:3]
            if score >= floor
        ]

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
        search_query = self.vector_store.fix_spelling(query)

        # 1. Retrieve relevant chunks with optional type filter
        matched_chunks, retrieval_latency_ms = self.retriever.retrieve(
            query=search_query,
            type_filter=type_filter,
            hybrid=hybrid,
        )

        # 2. Check relevance threshold: short-circuit before LLM generation if below threshold
        min_threshold = self.min_relevance_threshold
        best_score = max((score for _, score in matched_chunks), default=0.0)
        # A word no runbook uses, often a product they do not cover, asks for stronger evidence.
        # Cosine scores are not calibrated for this, so it needs the reranker.
        unknown_words = self.vector_store.unknown_words(query) if self.reranker else []
        if unknown_words:
            min_threshold = max(min_threshold, settings.HIGH_CONFIDENCE_THRESHOLD)
        if not matched_chunks or best_score < min_threshold:
            total_latency_ms = (time.perf_counter() - total_start) * 1000.0
            return RAGResponse(
                query=query,
                answer=REFUSAL,
                related=self._related(matched_chunks),
                confidence="low",
                retrieved_chunks=[c for c, _ in matched_chunks],
                latency_ms=round(total_latency_ms, 2),
                retrieval_latency_ms=round(retrieval_latency_ms, 2),
                generation_latency_ms=0.0,
                input_tokens=0,
                output_tokens=0,
                estimated_cost_usd=0.0,
            )

        # A language model gets the fix section as context. Quoted answers show it after the passages.
        fix = None
        if settings.SHOW_FIX_SECTION and self.reranker:
            fix = self.vector_store.fix_section([chunk for chunk, _ in matched_chunks])
        if fix and self.reranker:
            with_fix = [*matched_chunks, (fix, self.reranker.score(search_query, [fix.content])[0])]
            if not isinstance(self.llm_provider, ExtractiveProvider):
                matched_chunks = with_fix

        # 3. Generate grounded answer via LLM
        answer_text, citations, in_tokens, out_tokens, gen_latency_ms = self.llm_provider.generate(
            query=search_query, chunks=matched_chunks
        )
        if fix and isinstance(self.llm_provider, ExtractiveProvider) and citations:
            matched_chunks = with_fix
            answer_text += f"\n\n{self.llm_provider.quote(fix)}"
            citations = parse_citations_from_answer(answer_text, matched_chunks)

        confidence: Literal["high", "medium", "low"]
        # An answer that refuses, or cites nothing that was retrieved, is returned as a plain
        # refusal. This also drops any advice a model appends after "I don't know".
        if REFUSAL.rstrip(".") in answer_text or not citations:
            answer_text, citations, confidence = REFUSAL, [], "low"
        elif self.reranker and best_score >= settings.HIGH_CONFIDENCE_THRESHOLD and not unknown_words:
            confidence = "high"
        else:
            confidence = "medium"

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
            related=self._related(matched_chunks) if confidence == "low" else [],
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
