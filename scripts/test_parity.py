#!/usr/bin/env python3
"""
Checks that the Lambda handler returns the same passages and scores as the local pipeline.

    python scripts/test_parity.py                       # the handler, called in this process
    python scripts/test_parity.py --container-url URL   # a local container of the Lambda image

Set INFRARAG_API_KEY when the container requires a key.
"""

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from src.chain import create_chain
from src.lambda_handlers import ask

TEST_QUESTION = "What causes container Exit Code 137 and OOMKilled termination?"
INDEX_PATH = ROOT_DIR / "index_cache" / "local_bge_small"
MAX_SCORE_DELTA = 1e-3


def run_local(question: str) -> dict[str, Any]:
    """Answers with the chain every entry point ships."""
    chain = create_chain()
    chain.load_index(INDEX_PATH)
    response = chain.answer_question(question)
    return {
        "answer": response.answer,
        "confidence": response.confidence,
        "citations": [c.model_dump() for c in response.citations],
    }


def _event(question: str) -> dict[str, Any]:
    headers = {"x-api-key": os.environ.get("INFRARAG_API_KEY", "")}
    return {"rawPath": "/ask", "headers": headers, "body": json.dumps({"question": question})}


def _body(result: dict[str, Any]) -> dict[str, Any]:
    if result.get("statusCode") != 200:
        raise RuntimeError(f"Handler returned HTTP {result.get('statusCode')}: {result.get('body')}")
    return json.loads(result["body"])


def run_handler(question: str) -> dict[str, Any]:
    return _body(ask.handler(_event(question), None))


def run_container(container_url: str, question: str) -> dict[str, Any]:
    """Invokes the image through the AWS Runtime Interface Emulator."""
    request = Request(
        container_url,
        data=json.dumps(_event(question)).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(request, timeout=60) as resp:
        return _body(json.loads(resp.read().decode("utf-8")))


def differences(local: dict[str, Any], other: dict[str, Any]) -> list[str]:
    """Every way the two results differ. Empty means parity."""
    found = [f"{key} differs" for key in ("answer", "confidence") if local[key] != other[key]]
    ids = [[c["chunk_id"] for c in result["citations"]] for result in (local, other)]
    if ids[0] != ids[1]:
        return found + [f"citations differ: {ids[0]} and {ids[1]}"]
    for a, b in zip(local["citations"], other["citations"], strict=True):
        if abs(a["relevance_score"] - b["relevance_score"]) > MAX_SCORE_DELTA:
            found.append(f"{a['chunk_id']}: score {a['relevance_score']:.4f} and {b['relevance_score']:.4f}")
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--container-url", default="", help="Invocation URL of the container")
    args = parser.parse_args()

    local = run_local(TEST_QUESTION)
    other = run_container(args.container_url, TEST_QUESTION) if args.container_url else run_handler(TEST_QUESTION)
    for c in local["citations"]:
        print(f"{c['relevance_score']:.4f}  {c['chunk_id']}")

    problems = differences(local, other)
    for problem in problems:
        print(f"DIFFERENT: {problem}")
    print("Parity check failed." if problems else "Parity check passed.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
