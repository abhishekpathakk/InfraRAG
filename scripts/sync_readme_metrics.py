#!/usr/bin/env python3
"""Writes the results tables in README.md and docs/RAG_BENCHMARK.md from the benchmark reports.

benchmark_report.json is the headline: the latest blind run. benchmark_report_blind_v1.json keeps
the first blind run, so that its missed targets stay visible after a newer one.
"""

import json
import re
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
README_PATH = ROOT_DIR / "README.md"
BENCHMARK_DOC_PATH = ROOT_DIR / "docs" / "RAG_BENCHMARK.md"
EVALUATION_DIR = ROOT_DIR / "evaluation"

# (area, metric, section, key, target, unit). Latency is an upper limit, the rest are minimums.
TARGETS: list[tuple[str, str, str, str, float, str]] = [
    ("Answers", "**Evidence visible on the first screen**", "end_to_end", "evidence_on_first_page", 75, "%"),
    ("Answers", "Evidence anywhere in the answer, folded passages included", "end_to_end", "evidence_in_answer", 75, "%"),
    ("Answers", "Cites a passage holding the evidence (\"correct\")", "end_to_end", "correct", 75, "%"),
    ("Answers", "Precision when answering", "end_to_end", "precision_when_answering", 90, "%"),
    ("Refusal", "Negative rejection", "end_to_end", "negative_rejection", 90, "%"),
    ("Overall", "Truthfulness", "end_to_end", "truthfulness", 0.70, ""),
    ("Retrieval", "Recall@5", "retrieval", "recall@5", 85, "%"),
    ("Retrieval", "nDCG@10", "retrieval", "ndcg@10", 0.75, ""),
    ("Speed", "p95 latency on a laptop", "latency_ms", "p95", 1000, "ms"),
]


def counts(rate: dict[str, Any]) -> tuple[int, int]:
    hits, total = rate["n"].split("/")
    return int(hits), int(total)


def row(cells: list[str]) -> str:
    return "| " + " | ".join(cells) + " |"


def comparable(current: dict, earlier: dict) -> bool:
    return current["dataset_sha256"] == earlier["dataset_sha256"]


def generate_current_results(current: dict, earlier: dict) -> str:
    """Builds the README table. Reports are compared only when they used the same questions."""

    def rate(section: str, key: str) -> Callable[[dict], str]:
        return lambda r: str(r[section][key]["n"]) if key in r[section] else "not measured"

    def wrong(report: dict) -> str:
        right, answered = counts(report["end_to_end"]["precision_when_answering"])
        return f"{answered - right}/{counts(report['end_to_end']['correct'])[1]}"

    metrics: list[tuple[str, Callable[[dict], str]]] = [
        ("**Evidence visible on the first screen**", rate("end_to_end", "evidence_on_first_page")),
        ("Evidence anywhere in the answer, folded passages included", rate("end_to_end", "evidence_in_answer")),
        ("Answer cites a passage holding the evidence", rate("end_to_end", "correct")),
        ("Answered, but cited only other passages", wrong),
        ("Refused a question it could have answered", rate("end_to_end", "false_refusal")),
        ("Correctly refused unanswerable questions", rate("end_to_end", "negative_rejection")),
        ("Right passage in the top 5", rate("retrieval", "recall@5")),
        ("Truthfulness (-1 to +1)", lambda r: f"{r['end_to_end']['truthfulness']:.3f}"),
        ("Median latency on a laptop", lambda r: f"{r['latency_ms']['p50']:.0f} ms"),
    ]
    reports = {"Current pipeline": current}
    if comparable(current, earlier):
        reports = {"Earlier pipeline": earlier, **reports}
    lines = [row(["Metric", *reports]), "|" + "---|" * (len(reports) + 1)]
    lines += [row([name, *(get(r) for r in reports.values())]) for name, get in metrics]
    return "\n".join(lines)


def generate_target_results(report: dict) -> str:
    """Builds the target, result and verdict table for one report."""
    lines = [row(["Area", "Metric", "Target", "Result", "95% interval", "Verdict"]), "|" + "---|" * 6]
    for area, metric, section, key, target, unit in TARGETS:
        if key not in report[section]:
            continue  # reports from before this metric existed
        value = report[section][key]
        interval = "-"
        if isinstance(value, dict):
            hits, total = counts(value)
            # The unrounded rate decides, so 89.96% cannot pass as 90%
            met = total > 0 and 100 * hits / total >= target
            result = f"{value['pct']}% ({value['n']})"
            interval = f"{value['ci95'][0]}% to {value['ci95'][1]}%"
        else:
            met = value < target if unit == "ms" else value >= target
            result = f"{value:.0f} ms" if unit == "ms" else f"{value:.3f}"
        goal = f"under {target:.0f} ms" if unit == "ms" else f"at least {target:.0f}%" if unit else f"at least {target:.2f}"
        lines.append(row([area, metric, goal, result, interval, "met" if met else "**missed**"]))
    return "\n".join(lines)


def generate_band_results(report: dict) -> str:
    """Builds the confidence and related-passage summary, for reports that recorded them."""
    if "by_confidence" not in report:
        return "This run did not record confidence bands or related passages."
    lines = [
        row(["Confidence", "Questions", "Answered", "First screen shows the evidence", "Cites the right passage"]),
        "|" + "---|" * 5,
    ]
    for band, result in report["by_confidence"].items():
        lines.append(
            row(
                [
                    band,
                    str(result["questions"]),
                    str(result["answered"]),
                    result.get("evidence_on_first_page", {"n": "not measured"})["n"],
                    result["cited_right_passage"]["n"],
                ]
            )
        )
    related = report["related"]
    if related["supported"]:
        lines += [
            "",
            f"Wrongly refused questions whose evidence was among the related passages: "
            f"{related['evidence_when_wrongly_refused']['n']}. Rightly refused questions that still "
            f"showed related passages: {related['shown_when_rightly_refused']['n']}.",
        ]
    else:
        lines += ["", "This pipeline does not offer related passages with a refusal."]
    return "\n".join(lines)


def generate_benchmark_doc(current: dict, first_blind: dict) -> str:
    """Builds the results section of docs/RAG_BENCHMARK.md."""
    reports = [current] if comparable(current, first_blind) else [current, first_blind]
    parts = []
    for report in reports:
        parts += [
            f"### `bench_{report['split']}.json`",
            generate_target_results(report),
            generate_band_results(report),
        ]
    return "\n\n".join(parts)


def replace_results(path: Path, results: str) -> None:
    """Replaces the text between the results markers of a document."""
    content, count = re.subn(
        r"(<!-- results:start -->\n).*?(\n<!-- results:end -->)",
        lambda m: m.group(1) + results + m.group(2),
        path.read_text(encoding="utf-8"),
        flags=re.DOTALL,
    )
    if count != 1:
        sys.exit(f"{path.name} results markers not found")
    path.write_text(content, encoding="utf-8")


def load_report(name: str) -> dict:
    report: dict = json.loads((EVALUATION_DIR / name).read_text(encoding="utf-8"))
    if not report["split"].startswith("blind"):
        sys.exit(f"{name} holds the {report['split']} split. Published results must come from a blind split.")
    return report


def sync_benchmark_doc() -> None:
    results = generate_benchmark_doc(
        load_report("benchmark_report.json"), load_report("benchmark_report_blind_v1.json")
    )
    replace_results(BENCHMARK_DOC_PATH, results)


def sync_readme() -> None:
    results = generate_current_results(
        current=load_report("benchmark_report.json"), earlier=load_report("benchmark_baseline_report.json")
    )
    replace_results(README_PATH, results)


if __name__ == "__main__":
    sync_readme()
    sync_benchmark_doc()
