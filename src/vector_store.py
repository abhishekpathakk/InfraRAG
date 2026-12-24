"""
Vector Store implementation for InfraRAG.

Provides:
- BaseVectorStore: Abstract interface (swappable for S3 Vectors, pgvector, or OpenSearch)
- InMemoryVectorStore: Exact cosine + BM25 search with S3 and local serialization
"""

import json
import logging
import math
import re
import string
import time
from abc import ABC, abstractmethod
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np

from src.models import DocumentChunk

logger = logging.getLogger(__name__)


ENGLISH_STOPWORDS = {
    "a", "about", "above", "after", "again", "against", "all", "am", "an", "and", "any", "are", "aren't",
    "as", "at", "be", "because", "been", "before", "being", "below", "between", "both", "but", "by", "can",
    "can't", "cannot", "could", "couldn't", "did", "didn't", "do", "does", "doesn't", "doing", "don't",
    "down", "during", "each", "few", "for", "from", "further", "had", "hadn't", "has", "hasn't", "have",
    "haven't", "having", "he", "her", "here", "hers", "herself", "him", "himself", "his", "how", "i",
    "if", "in", "into", "is", "isn't", "it", "it's", "its", "itself", "let's", "me", "more", "most",
    "mustn't", "my", "myself", "no", "nor", "not", "of", "off", "on", "once", "only", "or", "other",
    "ought", "our", "ours", "ourselves", "out", "over", "own", "same", "shan't", "she", "should",
    "shouldn't", "so", "some", "such", "than", "that", "the", "their", "theirs", "them", "themselves",
    "then", "there", "these", "they", "this", "those", "through", "to", "too", "under", "until", "up",
    "very", "was", "wasn't", "we", "were", "weren't", "what", "when", "where", "which", "while", "who",
    "whom", "why", "with", "won't", "would", "wouldn't", "you", "your", "yours", "yourself", "yourselves",
}


# The tokenizer splits "didn't" at the apostrophe, which leaves "didn"
CONTRACTION_STEMS = {word.split("'")[0] for word in ENGLISH_STOPWORDS if "'" in word}

FUSION_DEPTH = 50  # candidates taken from each ranking before fusion
RRF_K = 60  # constant from Cormack et al., SIGIR 2009


def reciprocal_rank_fusion(rankings: list[list[int]], k: int = RRF_K) -> list[int]:
    """Merges rankings by summing 1 / (k + rank), so no score normalisation is needed."""
    fused: dict[int, float] = {}
    for ranking in rankings:
        for rank, idx in enumerate(ranking, start=1):
            fused[idx] = fused.get(idx, 0.0) + 1.0 / (k + rank)
    return sorted(fused, key=lambda idx: fused[idx], reverse=True)


MIN_SPELLING_LENGTH = 5  # shorter words are one letter away from too many others


def one_slip_away(word: str) -> set[str]:
    """Undoes one missing, wrong, swapped or doubled letter.

    Other extra letters are left alone: names such as Linkerd are a common word plus a letter.
    """
    letters = string.ascii_lowercase
    splits = [(word[:i], word[i:]) for i in range(len(word) + 1)]
    missing = {a + x + b for a, b in splits for x in letters}
    wrong = {a + x + b[1:] for a, b in splits if b for x in letters}
    swapped = {a + b[1] + b[0] + b[2:] for a, b in splits if len(b) > 1}
    doubled = {a + b[1:] for a, b in splits if len(b) > 1 and b[0] == b[1]}
    return missing | wrong | swapped | doubled


# Section headings that announce a remedy rather than a symptom or a cause
FIX_HEADING = re.compile(
    r"\b(fix(es|ing)?|resol(ve|ution|utions|ving)|solutions?|mitigat\w+|remed\w+|recover\w*|workarounds?"
    r"|how to|what to do|steps?|procedure|actions?|repair\w*|restor\w+)\b",
    re.IGNORECASE,
)


class BM25Index:
    """Lightweight in-memory Okapi BM25 keyword index for DevOps exact-token matching."""

    def __init__(self, k1: float = 1.5, b: float = 0.75):
        self.k1 = k1
        self.b = b
        self.doc_lengths: list[int] = []
        self.avg_doc_len: float = 0.0
        self.doc_freqs: dict[str, int] = {}
        self.term_freqs: list[dict[str, int]] = []
        self.num_docs: int = 0

    @staticmethod
    def tokenize(text: str) -> list[str]:
        """Tokenize text into lowercase words and alphanumeric incident identifiers, filtering common stopwords."""
        words = re.findall(r"\b[a-zA-Z0-9_\-\.]+\b", text.lower())
        return [w for w in words if w not in ENGLISH_STOPWORDS and len(w) > 1]

    def unknown_words(self, text: str) -> list[str]:
        """Words in text that no indexed document uses, such as a product the runbooks do not cover.

        Compound names are split, so `checkout-svc` is known if both parts are. Parts with digits are
        ignored: hostnames and ids are always unique.
        """
        return [
            part
            for token in self.tokenize(text)
            if token not in self.doc_freqs
            for part in re.split(r"[-._]", token)
            if part.isalpha() and len(part) > 2 and part not in self.doc_freqs and part not in ENGLISH_STOPWORDS | CONTRACTION_STEMS
        ]

    def fix_spelling(self, text: str) -> str:
        """Replaces unknown words by the most common indexed word one typing slip away, if there is one."""
        for word in set(self.unknown_words(text)):
            if len(word) >= MIN_SPELLING_LENGTH:
                known = [w for w in one_slip_away(word) if w in self.doc_freqs]
                if known:
                    best = max(known, key=lambda w: (self.doc_freqs[w], w))
                    text = re.sub(rf"\b{word}\b", best, text, flags=re.IGNORECASE)
        return text

    def index_documents(self, documents: list[str]) -> None:
        """Indexes a collection of document texts."""
        self.num_docs = len(documents)
        self.doc_lengths = []
        doc_freq_counts: Counter[str] = Counter()
        self.term_freqs = []

        total_tokens = 0
        for doc in documents:
            tokens = self.tokenize(doc)
            length = len(tokens)
            self.doc_lengths.append(length)
            total_tokens += length

            tf: dict[str, int] = dict(Counter(tokens))
            self.term_freqs.append(tf)
            for token in tf:
                doc_freq_counts[token] += 1

        self.doc_freqs = dict(doc_freq_counts)
        self.avg_doc_len = total_tokens / max(1, self.num_docs)

    def search(self, query: str, top_k: int = 30) -> list[tuple[int, float]]:
        """Scores documents for query and returns list of (doc_idx, score)."""
        tokens = self.tokenize(query)
        if not tokens or self.num_docs == 0:
            return []

        scores: list[float] = [0.0] * self.num_docs
        for token in tokens:
            df = self.doc_freqs.get(token, 0)
            if df == 0:
                continue
            # Lucene / BM25 Robertson IDF
            idf = math.log(1.0 + (self.num_docs - df + 0.5) / (df + 0.5))
            for idx in range(self.num_docs):
                f = self.term_freqs[idx].get(token, 0)
                if f > 0:
                    dl = self.doc_lengths[idx]
                    denom = f + self.k1 * (1.0 - self.b + self.b * (dl / self.avg_doc_len))
                    scores[idx] += idf * (f * (self.k1 + 1.0)) / denom

        ranked = [(idx, score) for idx, score in enumerate(scores) if score > 0.0]
        ranked.sort(key=lambda x: x[1], reverse=True)
        return ranked[:top_k]

    def to_dict(self) -> dict[str, Any]:
        """Serializes BM25 statistical model state into a JSON-compatible dict."""
        return {
            "k1": self.k1,
            "b": self.b,
            "num_docs": self.num_docs,
            "avg_doc_len": self.avg_doc_len,
            "doc_lengths": self.doc_lengths,
            "doc_freqs": self.doc_freqs,
            "term_freqs": self.term_freqs,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "BM25Index":
        """Reconstructs BM25 index directly from pre-computed serialized statistics."""
        idx = cls(k1=data.get("k1", 1.5), b=data.get("b", 0.75))
        idx.num_docs = data.get("num_docs", 0)
        idx.avg_doc_len = data.get("avg_doc_len", 0.0)
        idx.doc_lengths = data.get("doc_lengths", [])
        idx.doc_freqs = data.get("doc_freqs", {})
        idx.term_freqs = data.get("term_freqs", [])
        return idx


class BaseVectorStore(ABC):
    """Abstract Vector Store Interface."""

    def __init__(self) -> None:
        self.chunks: list[DocumentChunk] = []

    @abstractmethod
    def add_documents(self, chunks: list[DocumentChunk], embeddings: list[list[float]]) -> None:
        """Add document chunks and their corresponding embedding vectors."""
        pass

    @abstractmethod
    def similarity_search(
        self,
        query_embedding: list[float],
        top_k: int = 3,
        type_filter: str | None = None,
        query_text: str | None = None,
        dense_threshold: float | None = None,
    ) -> list[tuple[DocumentChunk, float]]:
        """Search top-k most similar document chunks and return (chunk, score) pairs, optionally filtered by type."""
        pass

    def unknown_words(self, text: str) -> list[str]:
        """Words in text that no indexed document uses. Empty when the store keeps no vocabulary."""
        return []

    def fix_spelling(self, text: str) -> str:
        """Repairs typing slips against the indexed vocabulary, when the store keeps one."""
        return text

    def fix_section(self, quoted: list[DocumentChunk]) -> DocumentChunk | None:
        """The fix section to show with these passages, best first. None when the store cannot tell."""
        return None

    @abstractmethod
    def save_local(self, directory: str | Path, embedding_model_id: str = "mock") -> None:
        """Persist index and metadata to local disk."""
        pass

    @abstractmethod
    def load_local(self, directory: str | Path, expected_model_id: str | None = None) -> None:
        """Load index and metadata from local disk."""
        pass

    @abstractmethod
    def save_to_s3(self, s3_client: Any, bucket: str, prefix: str = "faiss_index", embedding_model_id: str = "mock") -> None:
        """Uploads index artifacts to Amazon S3."""
        pass

    @abstractmethod
    def load_from_s3(
        self,
        s3_client: Any,
        bucket: str,
        prefix: str = "faiss_index",
        expected_model_id: str | None = None,
        target_dir: str | Path | None = None,
    ) -> None:
        """Downloads index artifacts from Amazon S3."""
        pass


class InMemoryVectorStore(BaseVectorStore):
    """Exact cosine search over an in-memory matrix, fused with BM25 by reciprocal rank."""

    def __init__(self, dimension: int = 1024):
        super().__init__()
        self.dimension = dimension
        self.chunks: list[DocumentChunk] = []
        self._matrix: Any = None
        self.bm25 = BM25Index()

    def add_documents(self, chunks: list[DocumentChunk], embeddings: list[list[float]]) -> None:
        if len(chunks) != len(embeddings):
            raise ValueError(f"Mismatch: {len(chunks)} chunks vs {len(embeddings)} embeddings")

        if not chunks:
            return

        new_rows = np.array(embeddings, dtype=np.float32)
        self._matrix = new_rows if self._matrix is None else np.vstack([self._matrix, new_rows])

        self.chunks.extend(chunks)
        # Update BM25 index with section header + body text
        self.bm25.index_documents([f"{c.section_title} {c.content}" for c in self.chunks])

    def similarity_search(
        self,
        query_embedding: list[float],
        top_k: int = 3,
        type_filter: str | None = None,
        query_text: str | None = None,
        dense_threshold: float | None = None,
    ) -> list[tuple[DocumentChunk, float]]:
        if not self.chunks:
            return []

        eligible = [i for i, c in enumerate(self.chunks) if not type_filter or c.type == type_filter]
        if not eligible:
            return []

        scores = self._dense_scores(query_embedding)
        dense_order = sorted(eligible, key=lambda i: scores[i], reverse=True)

        # Off-topic questions are gated on cosine alone; keyword overlap must not rescue them
        gated = dense_threshold is not None and scores[dense_order[0]] < dense_threshold
        if query_text and self.bm25.num_docs > 0 and not gated:
            depth = max(top_k, FUSION_DEPTH)
            allowed = set(eligible)
            keyword_order = [i for i, _ in self.bm25.search(query_text, self.bm25.num_docs) if i in allowed]
            order = reciprocal_rank_fusion([dense_order[:depth], keyword_order[:depth]])
        else:
            order = dense_order

        return [(self.chunks[i], max(0.0, min(1.0, float(scores[i])))) for i in order[:top_k]]

    def unknown_words(self, text: str) -> list[str]:
        return self.bm25.unknown_words(text)

    def fix_spelling(self, text: str) -> str:
        return self.bm25.fix_spelling(text)

    def fix_section(self, quoted: list[DocumentChunk]) -> DocumentChunk | None:
        """The next fix section in the best passage's document, unless one is already quoted.

        Runbooks put symptoms and remedies under separate headings, and a question that describes a
        symptom matches the symptom section.
        """
        best = quoted[0]
        document = [c for c in self.chunks if c.path == best.path]
        quoted_ids = {c.chunk_id for c in quoted if c.path == best.path}
        fixes = [n for n, c in enumerate(document) if FIX_HEADING.search(c.section_title)]
        if not fixes or any(document[n].chunk_id in quoted_ids for n in fixes):
            return None
        position = next(n for n, c in enumerate(document) if c.chunk_id == best.chunk_id)
        return document[next((n for n in fixes if n > position), fixes[0])]

    def _dense_scores(self, query_embedding: list[float]) -> Any:
        """Cosine similarity of the query to every chunk (vectors are unit length).

        Exhaustive search takes a few milliseconds at this corpus size and lets the type filter
        apply before ranking, so there is no approximate index to keep in sync.
        """
        return self._matrix @ np.array(query_embedding, dtype=np.float32)

    def save_local(self, directory: str | Path, embedding_model_id: str = "mock") -> None:
        path = Path(directory)
        path.mkdir(parents=True, exist_ok=True)

        # 1. Save chunks metadata
        metadata_file = path / "chunks.json"
        with open(metadata_file, "w", encoding="utf-8") as f:
            json.dump([chunk.model_dump() for chunk in self.chunks], f, indent=2)

        # 2. Save index metadata to prevent embedding model/dimension mismatch
        index_meta = {
            "embedding_model_id": embedding_model_id,
            "dimension": self.dimension,
            "total_chunks": len(self.chunks),
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        with open(path / "index_metadata.json", "w", encoding="utf-8") as f:
            json.dump(index_meta, f, indent=2)

        # 3. Save vectors
        np.save(str(path / "vectors.npy"), self._matrix)

        # 4. Save pre-computed BM25 keyword index state for fast zero-cost cold-starts
        if self.bm25.num_docs > 0:
            with open(path / "bm25_index.json", "w", encoding="utf-8") as f:
                json.dump(self.bm25.to_dict(), f)

        logger.info(f"Vector store persisted to {path} (model: {embedding_model_id}, dim: {self.dimension})")

    def load_local(self, directory: str | Path, expected_model_id: str | None = None) -> None:
        path = Path(directory)
        metadata_file = path / "chunks.json"
        if not metadata_file.exists():
            raise FileNotFoundError(f"Missing index metadata at {metadata_file}")

        # 1. Validate index metadata if present
        meta_file = path / "index_metadata.json"
        if meta_file.exists():
            with open(meta_file, "r", encoding="utf-8") as f:
                meta = json.load(f)
            stored_model = meta.get("embedding_model_id")
            stored_dim = meta.get("dimension")
            if expected_model_id and stored_model and stored_model != expected_model_id:
                raise ValueError(
                    f"Embedding model mismatch! Index was created with '{stored_model}', "
                    f"but current system is configured for '{expected_model_id}'. "
                    f"Re-run ingestion or update embedding provider."
                )
            if stored_dim and stored_dim != self.dimension:
                raise ValueError(
                    f"Vector dimension mismatch! Index has {stored_dim} dimensions, "
                    f"but vector store expects {self.dimension}."
                )

        # 2. Load chunk definitions
        with open(metadata_file, "r", encoding="utf-8") as f:
            raw_chunks = json.load(f)
            for item in raw_chunks:
                item.setdefault("source", "internal")
                item.setdefault("path", "")
                item.setdefault("type", "internal")
            self.chunks = [DocumentChunk(**item) for item in raw_chunks]

        # Rebuild or restore BM25 index on load (pre-computed json saves ~1.5s cold-start latency)
        bm25_file = path / "bm25_index.json"
        if bm25_file.exists():
            try:
                with open(bm25_file, "r", encoding="utf-8") as f:
                    self.bm25 = BM25Index.from_dict(json.load(f))
            except Exception as e:
                logger.warning(f"Could not load pre-computed BM25 index ({e}). Rebuilding...")
                self.bm25.index_documents([f"{c.section_title} {c.content}" for c in self.chunks])
        else:
            self.bm25.index_documents([f"{c.section_title} {c.content}" for c in self.chunks])

        # 3. Load vectors
        if not (path / "vectors.npy").exists():
            raise FileNotFoundError(f"No vectors found in {path}. Rebuild the index.")
        self._matrix = np.load(str(path / "vectors.npy"), allow_pickle=False)
        count = len(self._matrix)
        if not count == len(self.chunks) == self.bm25.num_docs:
            raise ValueError(
                f"Corrupt index at {path}: {len(self.chunks)} chunks, {count} vectors, "
                f"{self.bm25.num_docs} keyword documents. Rebuild the index."
            )

        logger.info(f"Vector store loaded {len(self.chunks)} chunks from {path}")

    def save_to_s3(self, s3_client: Any, bucket: str, prefix: str = "faiss_index", embedding_model_id: str = "mock") -> None:
        """Serializes and uploads index to Amazon S3."""
        if not self.chunks:
            raise ValueError("Refusing to upload an empty index: it would overwrite the good one in S3.")
        import tempfile
        with tempfile.TemporaryDirectory() as tmpdir:
            self.save_local(tmpdir, embedding_model_id=embedding_model_id)
            for file_path in Path(tmpdir).iterdir():
                s3_key = f"{prefix}/{file_path.name}"
                s3_client.upload_file(str(file_path), bucket, s3_key)
                logger.info(f"Uploaded {file_path.name} to s3://{bucket}/{s3_key}")

    def load_from_s3(
        self,
        s3_client: Any,
        bucket: str,
        prefix: str = "faiss_index",
        expected_model_id: str | None = None,
        target_dir: str | Path | None = None,
    ) -> None:
        """Downloads and deserializes index from Amazon S3.

        If target_dir is specified (e.g. /tmp/faiss_index in Lambda), downloaded files
        persist across invocations for high-performance warm-start reuse.
        """
        if target_dir is not None:
            dest_dir = Path(target_dir)
            dest_dir.mkdir(parents=True, exist_ok=True)
            for filename in ["chunks.json", "index_metadata.json", "vectors.npy", "bm25_index.json"]:
                s3_key = f"{prefix}/{filename}"
                try:
                    local_target = dest_dir / filename
                    s3_client.download_file(bucket, s3_key, str(local_target))
                except Exception as e:
                    logger.debug("Optional S3 index file %s not present: %s", s3_key, e)
            self.load_local(dest_dir, expected_model_id=expected_model_id)
        else:
            import tempfile
            with tempfile.TemporaryDirectory() as tmpdir:
                tmp_path = Path(tmpdir)
                for filename in ["chunks.json", "index_metadata.json", "vectors.npy", "bm25_index.json"]:
                    s3_key = f"{prefix}/{filename}"
                    try:
                        local_target = tmp_path / filename
                        s3_client.download_file(bucket, s3_key, str(local_target))
                    except Exception as e:
                        logger.debug("Optional S3 index file %s not present: %s", s3_key, e)
                self.load_local(tmp_path, expected_model_id=expected_model_id)
