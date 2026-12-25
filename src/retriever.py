"""
Retriever Module for InfraRAG.

Performs semantic search over indexed runbooks using query embeddings and top-k retrieval.
"""

import logging
import time
from src.embeddings import BaseEmbeddingProvider
from src.models import DocumentChunk
from src.reranker import BaseReranker
from src.vector_store import BaseVectorStore

logger = logging.getLogger(__name__)


class Retriever:
    """
    Coordinates query embedding and vector store similarity search.
    Provides confidence estimation based on cosine similarity thresholds.
    """

    def __init__(
        self,
        vector_store: BaseVectorStore,
        embedding_provider: BaseEmbeddingProvider,
        top_k: int = 3,
        min_relevance_threshold: float = 0.20,
        reranker: BaseReranker | None = None,
        rerank_candidates: int = 20,
    ):
        self.vector_store = vector_store
        self.embedding_provider = embedding_provider
        self.top_k = top_k
        self.min_relevance_threshold = min_relevance_threshold
        self.reranker = reranker
        self.rerank_candidates = rerank_candidates

    def retrieve(
        self,
        query: str,
        top_k: int | None = None,
        type_filter: str | None = None,
        hybrid: bool = True,
    ) -> tuple[list[tuple[DocumentChunk, float]], float]:
        """
        Retrieves top-k relevant chunks for a user query, optionally filtered by type.

        Returns:
            (results, latency_ms) where results is a list of (DocumentChunk, score)
        """
        start_time = time.perf_counter()
        k = top_k or self.top_k
        matches = self.candidates(query, k, type_filter, hybrid)
        if self.reranker:
            matches = sorted(matches, key=lambda pair: pair[1], reverse=True)[:k]
        latency_ms = (time.perf_counter() - start_time) * 1000.0
        logger.info(f"Retrieved {len(matches)} chunks in {latency_ms:.2f}ms (filter: {type_filter})")

        return matches, latency_ms

    def candidates(
        self, query: str, k: int, type_filter: str | None = None, hybrid: bool = True, further: int = 0
    ) -> list[tuple[DocumentChunk, float]]:
        """Returns at least the top k candidates in the order of the first search, scored by the reranker if there is one.

        With a reranker, up to `further` more follow. They are not scored, to save time, and carry 0.0.
        """

        # 1. Embed query
        query_vector = self.embedding_provider.embed_text(query)

        # 2. Fused dense + keyword candidates. The reranker, when present, owns the relevance
        # decision, so candidates are only gated on cosine when there is no reranker.
        scored = max(k, self.rerank_candidates) if self.reranker else k
        matches = self.vector_store.similarity_search(
            query_embedding=query_vector,
            top_k=scored + further if self.reranker else k,
            type_filter=type_filter,
            query_text=query if hybrid else None,
            dense_threshold=self.min_relevance_threshold if hybrid and not self.reranker else None,
        )

        # 3. Rescore each candidate together with the query
        if self.reranker and matches:
            chunks = [chunk for chunk, _ in matches]
            scores = self.reranker.score(query, [chunk.content for chunk in chunks[:scored]])
            matches = list(zip(chunks, scores + [0.0] * (len(chunks) - len(scores)), strict=True))
        return matches
