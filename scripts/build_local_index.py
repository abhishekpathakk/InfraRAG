#!/usr/bin/env python3
"""Builds the local BGE-small index from data/ through the same path as every other entry point."""

import argparse
import logging
import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from src.chain import RAGChain
from src.config import settings
from src.embeddings import LocalFastEmbedProvider

DEFAULT_OUTPUT_DIR = settings.BASE_DIR / "index_cache" / "local_bge_small"


def build_local_index(data_dir: Path = settings.DATA_DIR, output_dir: Path = DEFAULT_OUTPUT_DIR) -> int:
    chain = RAGChain(embedding_provider=LocalFastEmbedProvider())
    total = chain.ingest_directory(data_dir)
    chain.save_index(output_dir)
    return total


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=settings.DATA_DIR)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()
    started = time.perf_counter()
    count = build_local_index(args.data_dir, args.output_dir)
    print(f"Indexed {count} chunks into {args.output_dir} in {time.perf_counter() - started:.0f}s")
