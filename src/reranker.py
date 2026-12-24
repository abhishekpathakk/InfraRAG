"""Cross-encoder reranking.

A bi-encoder scores the query and passage separately, so off-topic questions still get high
cosine scores. A cross-encoder reads both together. It orders results better, and its score
separates answerable from unanswerable questions well enough to drive refusal.
"""

import hashlib
import logging
import math
import os
from abc import ABC, abstractmethod
from pathlib import Path

from src.config import settings

logger = logging.getLogger(__name__)


class BaseReranker(ABC):
    @abstractmethod
    def score(self, query: str, passages: list[str]) -> list[float]:
        """Returns one relevance score in [0, 1] per passage."""


class CrossEncoderReranker(BaseReranker):
    """MiniLM cross-encoder on ONNX Runtime (Apache-2.0, runs locally on CPU)."""

    def __init__(
        self,
        model_name: str = settings.RERANKER_MODEL_ID,
        expected_sha256: str | None = settings.RERANKER_ONNX_SHA256,
        cache_dir: str | None = None,
        threads: int | None = settings.RERANKER_THREADS,
    ):
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        self.model_name = model_name
        self._model = TextCrossEncoder(
            model_name=model_name, cache_dir=cache_dir or os.getenv("FASTEMBED_CACHE_PATH"), threads=threads
        )
        if expected_sha256:
            self._verify(expected_sha256)

    def _verify(self, expected: str) -> None:
        model_dir = getattr(self._model.model, "_model_dir", None)
        files = sorted(Path(model_dir).rglob("*.onnx")) if model_dir else []
        if not files:
            raise RuntimeError("Reranker integrity check failed: no ONNX file found")
        actual = hashlib.sha256(files[0].read_bytes()).hexdigest()
        if actual != expected:
            raise RuntimeError(f"Reranker integrity violation: expected {expected}, got {actual}")

    def score(self, query: str, passages: list[str]) -> list[float]:
        # One passage per run: a batch pads every passage to the longest, about doubling CPU time
        logits = self._model.rerank(query, passages, batch_size=1)
        return [1 / (1 + math.exp(-float(logit))) for logit in logits]


def get_reranker() -> BaseReranker | None:
    return CrossEncoderReranker() if settings.RERANKER_ENABLED else None
