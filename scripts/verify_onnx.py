"""Download the embedding and reranker models and check each ONNX file's SHA-256."""
import hashlib
import os
import sys
from pathlib import Path
from typing import Any

from fastembed import TextEmbedding
from fastembed.rerank.cross_encoder import TextCrossEncoder

# (loader class, model name, ONNX path inside the model directory, expected SHA-256)
MODELS: list[tuple[Any, str, str, str]] = [
    (
        TextEmbedding,
        "BAAI/bge-small-en-v1.5",
        "model_optimized.onnx",
        "51f1bd0addd6e859e42c2c8021a5e5461385bb676a649f4b269aa445449f2431",
    ),
    (
        TextCrossEncoder,
        "Xenova/ms-marco-MiniLM-L-6-v2",
        "onnx/model.onnx",
        "c623d0bcb99f4622beb413eaef00cfbe5db20df9f1dd982da4b4f26022881870",
    ),
]


def verify(loader: Any, name: str, onnx_path: str, expected: str, cache_path: str) -> None:
    print(f"Downloading {name} into {cache_path}")
    model = loader(model_name=name, cache_dir=cache_path)
    onnx_file = Path(model.model._model_dir) / onnx_path

    if not onnx_file.is_file():
        sys.exit(f"ERROR: {name}: {onnx_file} not found")

    actual = hashlib.sha256(onnx_file.read_bytes()).hexdigest()
    if actual != expected:
        sys.exit(f"ERROR: {name}: SHA-256 mismatch, expected {expected}, got {actual}")

    print(f"OK {name}: {onnx_path} {actual}")


def main() -> None:
    cache_path = os.environ.get("FASTEMBED_CACHE_PATH", "/tmp/fastembed_cache")
    for loader, name, onnx_path, expected in MODELS:
        verify(loader, name, onnx_path, expected, cache_path)


if __name__ == "__main__":
    main()
