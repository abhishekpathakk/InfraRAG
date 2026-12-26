#!/usr/bin/env python3
"""End-to-end RAG benchmark for InfraRAG. See docs/RAG_BENCHMARK.md for the method.

A retrieved chunk is relevant only if it contains the question's verbatim evidence
string, so scores do not depend on how documents were chunked. Everything runs at the
shipped configuration unless a flag overrides it.

    python evaluation/benchmark.py --split dev
    python evaluation/benchmark.py --split blind_v4 --output evaluation/benchmark_report.json

benchmark_report.json is the headline report that the README and docs tables are built from. Write
only a blind split there, and run a blind split only once.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import statistics
import sys
import time
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
REFUSAL = "I don't know based on the provided runbooks"
RANK_DEPTH = 10
SPLITS = ("dev", "test", "blind", "blind_v2", "blind_v3", "blind_v4")
BANDS = ("high", "medium", "low")

# CI floors for the test split. They sit two to four questions below the measured result, so they
# catch a real regression without failing on a single flipped question.
FLOORS = {
    ("retrieval", "recall@5"): 80.0,
    ("end_to_end", "correct"): 70.0,
    ("end_to_end", "evidence_on_first_page"): 64.0,  # 27/37 when the floor was set
    ("end_to_end", "evidence_in_answer"): 67.0,  # the headline: 28/37 when the floor was set
    ("end_to_end", "negative_rejection"): 84.0,
    ("end_to_end", "truthfulness"): 0.60,
}


def normalize(text: str) -> str:
    """Joins lines, and reads the HTML code tags of one older label as the Markdown that the pages use now."""
    return re.sub(r"\s+", " ", re.sub(r"</?code>", "`", text))


def wilson(successes: int, total: int, z: float = 1.96) -> list[float]:
    """95% Wilson score interval, in percent."""
    if total == 0:
        return [0.0, 0.0]
    p = successes / total
    denom = 1 + z**2 / total
    centre = (p + z**2 / (2 * total)) / denom
    margin = z * math.sqrt(p * (1 - p) / total + z**2 / (4 * total**2)) / denom
    return [round(100 * max(0.0, centre - margin), 1), round(100 * min(1.0, centre + margin), 1)]


def rate(flags: list[bool]) -> dict[str, Any]:
    hits = sum(flags)
    return {
        "pct": round(100 * hits / len(flags), 1) if flags else None,
        "n": f"{hits}/{len(flags)}",
        "ci95": wilson(hits, len(flags)),
    }


def grade(item: dict[str, Any], refused: bool, cited_text: str) -> int:
    """CRAG-style three-way grade: +1 correct, 0 missing, -1 wrong.

    An answer is correct when a chunk it cites contains the evidence, even if the answer text does
    not show it: "evidence_on_first_page" is the strict, user-visible measure. For an unanswerable
    question the only correct behaviour is to refuse (RGB "negative rejection").
    """
    if not item["answerable"]:
        return 1 if refused else -1
    if refused:
        return 0
    return 1 if item["evidence"] in cited_text else -1


def first_page(answer: str, citations: list[Any]) -> str:
    """The part of the answer both screens show at once. Passages of other pages are folded away."""
    kept, best = "", None
    for c in sorted(citations, key=lambda c: answer.find(f"[{c.source_file}#{c.chunk_id}]")):
        passage, marker, rest = answer.partition(f"[{c.source_file}#{c.chunk_id}]")
        if marker:
            answer, best = rest, best or c.path
            kept += passage if c.path == best else ""
    return kept + answer


def by_confidence(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Results for each confidence label. The rates cover answered questions, unanswerable included."""
    bands = {}
    for band in [*BANDS, *sorted({row["confidence"] for row in rows} - set(BANDS))]:
        members = [row for row in rows if row["confidence"] == band]
        answered = [row for row in members if not row["refused"]]
        bands[band] = {
            "questions": len(members),
            "answered": len(answered),
            "evidence_on_first_page": rate([row["on_first_page"] for row in answered]),
            "evidence_in_answer": rate([row["in_answer"] for row in answered]),
            "cited_right_passage": rate([row["grade"] == 1 for row in answered]),
        }
    return bands


def related_passages(rows: list[dict[str, Any]], supported: bool) -> dict[str, Any]:
    """How useful the passages offered with a refusal are. They never count towards correctness."""
    refused = [row for row in rows if row["refused"]]
    wrongly = [row for row in refused if row["answerable"]]
    rightly = [row for row in refused if not row["answerable"]]
    return {
        "supported": supported,
        "evidence_when_wrongly_refused": rate([row["in_related"] for row in wrongly]),
        "shown_when_wrongly_refused": rate([row["related"] > 0 for row in wrongly]),
        "shown_when_rightly_refused": rate([row["related"] > 0 for row in rightly]),
    }


def run(chain: Any, items: list[dict[str, Any]]) -> dict[str, Any]:
    ranks: list[int | None] = []
    grades: dict[bool, list[int]] = {True: [], False: []}
    latencies: list[float] = []
    verbatim: list[bool] = []
    on_first: list[bool] = []
    rows = []
    # Related passages are citations without text, so their content is looked up in the index
    store = getattr(chain, "vector_store", None)
    contents = {(c.path, c.chunk_id): c.content for c in getattr(store, "chunks", [])}
    supports_related = False
    for item in items:
        if item["answerable"]:
            # Chunks are compared with whitespace collapsed, so evidence that spans lines must be too
            item = {**item, "evidence": normalize(item["evidence"])}
        started = time.perf_counter()
        response = chain.answer_question(item["query"])
        latencies.append((time.perf_counter() - started) * 1000)
        refused = REFUSAL in response.answer
        cited_ids = {(c.path, c.chunk_id) for c in response.citations}
        cited = " ".join(
            normalize(c.content) for c in response.retrieved_chunks if (c.path, c.chunk_id) in cited_ids
        )
        opening = first_page(response.answer, response.citations)
        score = grade(item, refused, cited)
        grades[item["answerable"]].append(score)

        supports_related = supports_related or hasattr(response, "related")
        related = getattr(response, "related", None) or []
        known = contents | {(c.path, c.chunk_id): c.content for c in response.retrieved_chunks}
        related_text = " ".join(normalize(known.get((c.path, c.chunk_id), "")) for c in related)

        rank = None
        in_answer = on_first_page = False
        if item["answerable"]:
            matches, _ = chain.retriever.retrieve(item["query"], top_k=RANK_DEPTH)
            for position, (chunk, _) in enumerate(matches, start=1):
                if item["evidence"] in normalize(chunk.content):
                    rank = position
                    break
            ranks.append(rank)
            in_answer = not refused and item["evidence"] in normalize(response.answer)
            on_first_page = not refused and item["evidence"] in normalize(opening)
            verbatim.append(in_answer)
            on_first.append(on_first_page)
        rows.append(
            {
                "id": item["id"],
                "query": item["query"],
                "answerable": item["answerable"],
                "rank": rank,
                "refused": refused,
                "grade": score,
                "in_answer": in_answer,
                "on_first_page": on_first_page,
                "confidence": getattr(response, "confidence", None) or "unlabelled",
                "related": len(related),
                "in_related": item["answerable"] and item["evidence"] in related_text,
            }
        )

    answerable, negatives = grades[True], grades[False]
    answered = [g for g in answerable if g != 0]
    every = answerable + negatives
    return {
        "retrieval": {
            **{f"recall@{k}": rate([r is not None and r <= k for r in ranks]) for k in (1, 3, 5, 10)},
            "mrr@10": round(statistics.mean(1 / r if r else 0 for r in ranks), 3),
            "ndcg@10": round(statistics.mean(1 / math.log2(r + 1) if r else 0 for r in ranks), 3),
        },
        "end_to_end": {
            "evidence_on_first_page": rate(on_first),
            "evidence_in_answer": rate(verbatim),
            "correct": rate([g == 1 for g in answerable]),
            "false_refusal": rate([g == 0 for g in answerable]),
            "precision_when_answering": rate([g == 1 for g in answered]),
            "negative_rejection": rate([g == 1 for g in negatives]),
            "truthfulness": round(statistics.mean(every), 3),
        },
        "by_confidence": by_confidence(rows),
        "related": related_passages(rows, supports_related),
        "latency_ms": {
            "p50": round(statistics.median(latencies), 1),
            "p95": round(sorted(latencies)[max(0, math.ceil(0.95 * len(latencies)) - 1)], 1),
        },
        "rows": rows,
    }


def failures(report: dict[str, Any]) -> list[str]:
    """Lists every metric below its floor."""
    found = []
    for (section, metric), floor in FLOORS.items():
        value = report[section][metric]
        value = value["pct"] if isinstance(value, dict) else value
        if value is None or value < floor:
            found.append(f"{metric}: {value} is below {floor}")
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--split", choices=SPLITS, default="dev")
    parser.add_argument("--index", type=Path, default=ROOT_DIR / "index_cache" / "local_bge_small")
    parser.add_argument("--threshold", type=float, default=None, help="Override the shipped refusal threshold")
    parser.add_argument("--code-root", type=Path, default=ROOT_DIR, help="Benchmark another checkout's src/")
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--check", action="store_true", help="Exit 1 if the test split falls below the CI floors")
    args = parser.parse_args()
    if args.check and args.split != "test":
        parser.error("--check applies to --split test, which the floors were set for")

    sys.path.insert(0, str(args.code_root.resolve()))
    from src import chain as chain_module

    dataset = ROOT_DIR / "evaluation" / f"bench_{args.split}.json"
    items = json.loads(dataset.read_text(encoding="utf-8"))
    # Checkouts from before create_chain() existed are benchmarked through RAGChain
    chain = getattr(chain_module, "create_chain", chain_module.RAGChain)()
    if args.threshold is not None:
        chain.min_relevance_threshold = chain.retriever.min_relevance_threshold = args.threshold
    chain.vector_store.load_local(args.index)

    report = {
        "split": args.split,
        "dataset_sha256": hashlib.sha256(dataset.read_bytes()).hexdigest(),
        "chunks": len(chain.vector_store.chunks),
        "threshold": chain.min_relevance_threshold,
        "generator": "extractive (no LLM)",
        **run(chain, items),
    }
    print(json.dumps({k: v for k, v in report.items() if k != "rows"}, indent=2))
    first = report["end_to_end"]["evidence_on_first_page"]
    shown, cited = report["end_to_end"]["evidence_in_answer"], report["end_to_end"]["correct"]
    print(f"Evidence visible without opening anything: {first['n']} ({first['pct']}%)")
    print(f"Answer text shows the evidence: {shown['n']} ({shown['pct']}%)")
    print(f"Answer cites a passage with the evidence: {cited['n']} ({cited['pct']}%)")
    if args.output:
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if args.check and (problems := failures(report)):
        sys.exit("Benchmark gate failed:\n  " + "\n  ".join(problems))


if __name__ == "__main__":
    main()
