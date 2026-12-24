#!/usr/bin/env python3
"""Writes the README results table from the committed benchmark reports."""

import json
import re
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
README_PATH = ROOT_DIR / "README.md"
EVALUATION_DIR = ROOT_DIR / "evaluation"


def generate_current_results(current: dict, earlier: dict) -> str:
    """Builds the headline table from the two blind-split benchmark reports."""

    def wrong(report: dict) -> str:
        graded = [r for r in report["rows"] if r["id"] in answerable]
        return f"{sum(r['grade'] == -1 for r in graded)}/{len(graded)}"

    dataset = json.loads((EVALUATION_DIR / "bench_blind.json").read_text(encoding="utf-8"))
    answerable = {item["id"] for item in dataset if item["answerable"]}
    rows = [
        ("Right passage in the top 5", lambda r: r["retrieval"]["recall@5"]["n"]),
        ("Answered, citing the right passage", lambda r: r["end_to_end"]["correct"]["n"]),
        ("Answered wrongly", wrong),
        ("Correctly refused unanswerable questions", lambda r: r["end_to_end"]["negative_rejection"]["n"]),
        ("Truthfulness (-1 to +1)", lambda r: f"{r['end_to_end']['truthfulness']:.3f}"),
        ("Median latency on a laptop", lambda r: f"{r['latency_ms']['p50']:.0f} ms"),
    ]
    lines = ["| Metric | Earlier pipeline | Current pipeline |", "|---|---|---|"]
    return "\n".join(lines + [f"| {name} | {get(earlier)} | {get(current)} |" for name, get in rows])


def sync_readme() -> None:
    results = generate_current_results(
        current=json.loads((EVALUATION_DIR / "benchmark_report.json").read_text(encoding="utf-8")),
        earlier=json.loads((EVALUATION_DIR / "benchmark_baseline_report.json").read_text(encoding="utf-8")),
    )
    content, count = re.subn(
        r"(<!-- results:start -->\n).*?(\n<!-- results:end -->)",
        lambda m: m.group(1) + results + m.group(2),
        README_PATH.read_text(encoding="utf-8"),
        flags=re.DOTALL,
    )
    if count != 1:
        sys.exit("README.md results markers not found")
    README_PATH.write_text(content, encoding="utf-8")


if __name__ == "__main__":
    sync_readme()
