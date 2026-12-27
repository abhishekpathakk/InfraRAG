"""
RAG Orchestration Chain for InfraRAG.

Coordinates the complete lifecycle:
- Ingestion: Documents -> Chunker -> Embeddings -> vector store -> S3/Disk
- Query: User Question -> Embedding -> Vector Search -> Grounded LLM Prompt -> Answer + Citations
- Observability: Latency, token metrics, and cost calculation
"""

import logging
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Literal

from src.chunker import MarkdownChunker, dedupe_chunks
from src.config import settings
from src.embeddings import BaseEmbeddingProvider, MockEmbeddingProvider, get_embedding_provider
from src.generator import REFUSAL, BaseLLMProvider, get_llm_provider, is_topic, names_topic, spell_out
from src.models import Citation, DocumentChunk, RAGResponse
from src.about import ABOUT_FILE, ABOUT_PASSAGES, ABOUT_THRESHOLD, about_query, asks, is_vague
from src.chooser import Choice, ChooserChain, GeminiChooser, get_chooser
from src.passages import select_passages
from src.products import missing_products
from src.reranker import BaseReranker, get_reranker
from src.retriever import Retriever
from src.vector_store import BaseVectorStore, InMemoryVectorStore

logger = logging.getLogger(__name__)

# Waiting for a thread limits the whole second search, as in src/chooser.py
_SECOND_SEARCHES = ThreadPoolExecutor(max_workers=2, thread_name_prefix="second-search")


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
        chooser: ChooserChain | GeminiChooser | None = None,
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
        self.chooser = chooser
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

    def cut_directory(
        self, runbook_dir: Path | str, recursive: bool = True, source: str | None = None, doc_type: str | None = None
    ) -> list[DocumentChunk]:
        """Every passage of the Markdown files in a directory, without repeats."""
        dir_path = Path(runbook_dir)
        md_files = sorted(f for f in dir_path.glob("**/*.md" if recursive else "*.md") if f.is_file() and not f.name.startswith("."))
        if not md_files:
            logger.warning(f"No .md files found in {dir_path}")
        chunks = dedupe_chunks(
            chunk for file in md_files for chunk in self.chunker.chunk_markdown_file(file, source=source, doc_type=doc_type)
        )
        logger.info(f"Generated {len(chunks)} chunks from {len(md_files)} documents in {dir_path}.")
        return chunks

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
        all_chunks = self.cut_directory(runbook_dir, recursive, source, doc_type)
        if not all_chunks:
            return 0

        # Batch embed chunks
        contents = [c.content for c in all_chunks]
        embeddings = self.embedding_provider.embed_batch(contents)

        # Store in vector store
        self.vector_store.add_documents(all_chunks, embeddings)
        elapsed = (time.perf_counter() - start) * 1000.0
        logger.info(f"Indexed {len(all_chunks)} chunks in {elapsed:.2f}ms.")

        return len(all_chunks)

    def _about_project(self, query: str, type_filter: str | None) -> tuple[str, list[tuple[DocumentChunk, float]]] | None:
        """The reworded question and the scored About page, when the question is about this project and the page fits."""
        reworded = about_query(query) if self.reranker and type_filter != "public" else None
        page = [c for c in self.vector_store.chunks if c.source_file == ABOUT_FILE] if reworded else []
        if not reworded or not page or not self.reranker:
            return None
        scores = self.reranker.score(reworded, [chunk.content for chunk in page])
        ranked = sorted(zip(page, scores, strict=True), key=lambda pair: pair[1], reverse=True)
        return (reworded, ranked) if ranked[0][1] >= ABOUT_THRESHOLD else None

    def _related(
        self, matches: list[tuple[DocumentChunk, float]], picked: Sequence[tuple[DocumentChunk, float]] = ()
    ) -> list[Citation]:
        """The closest passages to show with a refusal, best first. If none scores enough, the ones the model picked."""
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
            for chunk, score in [match for match in matches[:3] if match[1] >= floor] or picked
        ]

    @staticmethod
    def _other_product(question: str, passages: Sequence[tuple[DocumentChunk, float]]) -> bool:
        """True when the question names a product and none of the passages does."""
        return bool(passages) and bool(missing_products(question, [f"{c.path} {c.content}" for c, _ in passages]))

    def _search_again(
        self, question: str, type_filter: str | None, hybrid: bool
    ) -> tuple[list[str], Choice, list[tuple[DocumentChunk, float]]] | None:
        """Searches in the words the model expects in the documents, and lets it choose once more for the same question.

        Returns the words, the choice and the chosen passages, or None when the model cannot be used right now.
        """
        reworded = self.chooser.reword(question) if self.chooser else None
        if not reworded or not self.chooser or not self.reranker:
            return None
        queries = [self.vector_store.fix_spelling(spell_out(query)) for query in reworded.queries]
        chunks = self.retriever.merged(queries, settings.CHOOSER_CANDIDATES, type_filter, hybrid)
        choice = self.chooser.choose(question, [chunk.content for chunk in chunks]) if chunks else None
        if not choice:
            return None
        choice.input_tokens += reworded.input_tokens
        choice.output_tokens += reworded.output_tokens
        picked = [chunks[i] for i in choice.picks]
        # Only what was picked is scored, because scoring takes most of the time of a search
        scores = self.reranker.score(queries[0], [chunk.content for chunk in picked]) if picked else []
        return queries, choice, list(zip(picked, scores, strict=True))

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
        asked = query
        search_query = self.vector_store.fix_spelling(spell_out(query))

        # 1. Retrieve relevant chunks with optional type filter
        top_k = self.retriever.top_k
        about = self._about_project(query, type_filter)
        question = asked  # as the hosted model gets it
        topic = False
        if about:
            query, candidates = about
            question, search_query, further = query, query, []
        else:
            topic = is_topic(search_query)
            if topic and not asks(search_query):
                # A bare word is no question, so its page was not taken for an answer: `docker` was refused.
                # With "What is" alone, `oomkilled` lost its fix
                word = search_query.strip(" ?.!")
                search_query, question = f"What is {word}?", f"What is {word}, and if it is an error, how is it fixed?"
            extra = settings.CHOOSER_CANDIDATES - settings.RERANK_CANDIDATES if self.chooser else 0
            candidates = self.retriever.candidates(search_query, top_k, type_filter, hybrid, further=extra)
            # Only the hosted model reads these, because the reranker did not score them
            scored = max(top_k, settings.RERANK_CANDIDATES) if self.reranker else top_k
            candidates, further = candidates[:scored], candidates[scored:]
            if topic:
                candidates = [pair for pair in candidates if names_topic(search_query, pair[0])]
                further = [pair for pair in further if names_topic(search_query, pair[0])]
        matched_chunks = sorted(candidates, key=lambda pair: pair[1], reverse=True)[:top_k]
        retrieval_latency_ms = (time.perf_counter() - total_start) * 1000.0

        # 2. Check relevance threshold: short-circuit before LLM generation if below threshold
        min_threshold = self.min_relevance_threshold
        best_score = max((score for _, score in matched_chunks), default=0.0)
        # A word no runbook uses, often a product they do not cover, asks for stronger evidence.
        # Cosine scores are not calibrated for this, so it needs the reranker.
        # A repaired typo is not unknown.
        unknown_words = self.vector_store.unknown_words(self.vector_store.fix_spelling(query)) if self.reranker else []
        if unknown_words:
            min_threshold = max(min_threshold, settings.UNKNOWN_WORD_THRESHOLD)

        # A hosted model may choose instead. Clearly off-topic questions are refused without asking it
        choice = None
        choice_start = time.perf_counter()
        if self.chooser and self.reranker and best_score >= settings.CHOOSER_FLOOR:
            choice = self.chooser.choose(question, [chunk.content for chunk, _ in candidates + further])
        chosen_by: Literal["search", "gemini"] = "gemini" if choice else "search"
        picked = [(candidates + further)[i] for i in choice.picks] if choice else []
        if self._other_product(search_query, picked):
            picked = []
        # The reranker scores the topic, not the answer: at any cutoff, about a quarter of its passages
        # missed the point. So only a model that read the passages can call an answer complete
        complete = choice is not None and choice.complete and not choice.conflict and not is_topic(query)
        if about and is_vague(asked):  # the model saw the reworded question, which sounds clearer than the visitor's
            complete = False
        if choice:
            # When the search is doubtful too, an incomplete answer was right only 1 time in 8. It is refused, and
            # its pages are listed as related
            answered = bool(picked) and (complete or best_score >= settings.RELATED_THRESHOLD)
        else:
            answered = bool(matched_chunks) and best_score >= min_threshold

        # The right page is often missing from the first search when the question is in everyday words, such as
        # "api creds in every pod" for automountServiceAccountToken. So a refusal gets one more search in other words
        searched_again_for: list[str] = []
        waited = time.perf_counter() - total_start
        if choice and not answered and not about and not topic and waited <= settings.SECOND_SEARCH_START_SECONDS:
            try:
                second = _SECOND_SEARCHES.submit(self._search_again, question, type_filter, hybrid).result(
                    timeout=settings.SECOND_SEARCH_SECONDS
                )
            except Exception as e:  # the refusal stands whatever goes wrong here
                logger.warning(f"The second search failed ({type(e).__name__}).")
                second = None
            if second:
                searched_again_for, again, found = second
                again.input_tokens += choice.input_tokens
                again.output_tokens += choice.output_tokens
                sure = again.complete and not again.conflict
                if found and not self._other_product(search_query, found) and (sure or max(score for _, score in found) >= settings.RELATED_THRESHOLD):
                    picked, complete, answered = found, sure, True
                choice = again
        choice_latency_ms = (time.perf_counter() - choice_start) * 1000.0

        if not answered:
            total_latency_ms = (time.perf_counter() - total_start) * 1000.0
            return RAGResponse(
                query=asked,
                answer=REFUSAL,
                related=self._related(matched_chunks, picked),
                confidence="low",
                retrieved_chunks=[c for c, _ in matched_chunks],
                latency_ms=round(total_latency_ms, 2),
                retrieval_latency_ms=round(retrieval_latency_ms, 2),
                chosen_by=chosen_by,
                searched_again_for=searched_again_for,
                generation_latency_ms=round(choice_latency_ms, 2),
                input_tokens=choice.input_tokens if choice else 0,
                output_tokens=choice.output_tokens if choice else 0,
                estimated_cost_usd=0.0,
            )

        # 3. Choose the passages, then quote them or let the LLM answer from them
        reranker = self.reranker
        if choice:
            passages = picked
        else:
            passages = select_passages(
                search_query,
                candidates,
                keep=ABOUT_PASSAGES if about else top_k,
                page_of=self.vector_store.page,
                score=(lambda text: reranker.score(search_query, [text])[0]) if reranker and not about else None,
            )
        answer_text, citations, in_tokens, out_tokens, gen_latency_ms = self.llm_provider.generate(
            query=search_query, chunks=passages
        )
        gen_latency_ms += choice_latency_ms
        if choice:
            in_tokens, out_tokens = in_tokens + choice.input_tokens, out_tokens + choice.output_tokens

        confidence: Literal["high", "medium", "low"]
        # An answer that refuses, cites nothing that was retrieved, or is about another product than
        # the question names, is returned as a plain refusal. This also drops any advice a model appends after "I don't know".
        cited = {(c.path, c.chunk_id) for c in citations}
        quoted = [f"{c.path} {c.content}" for c, _ in passages if (c.path, c.chunk_id) in cited]
        if (
            REFUSAL.rstrip(".") in answer_text
            or not citations
            or (self.reranker and missing_products(search_query, quoted))
        ):
            answer_text, citations, confidence = REFUSAL, [], "low"
        elif complete:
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
            query=asked,
            answer=answer_text,
            citations=citations,
            related=self._related(matched_chunks) if confidence == "low" else [],
            confidence=confidence,
            retrieved_chunks=[c for c, _ in passages],
            conflict=bool(choice and choice.conflict and len(citations) > 1),
            chosen_by=chosen_by,
            searched_again_for=searched_again_for,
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
    return RAGChain(embedding_provider=provider, reranker=reranker, chooser=get_chooser())
