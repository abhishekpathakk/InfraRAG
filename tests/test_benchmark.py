"""Tests for the benchmark scorer and the results tables, using small fake chains and reports."""

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from evaluation import benchmark
from scripts import sync_readme_metrics as sync

EVIDENCE = "restart the widget"
CHUNKS = {
    "right": SimpleNamespace(source_file="a.md", path="data/a.md", chunk_id="right", content="To fix it,\n restart the  widget."),
    "wrong": SimpleNamespace(source_file="b.md", path="data/b.md", chunk_id="wrong", content="Something else."),
}


def response(answer: str, cited: list[str], retrieved: list[str], **extra: Any) -> SimpleNamespace:
    return SimpleNamespace(
        answer=answer,
        citations=[CHUNKS[name] for name in cited],
        retrieved_chunks=[CHUNKS[name] for name in retrieved],
        **extra,
    )


def refusal(**extra: Any) -> SimpleNamespace:
    return response(f"{benchmark.REFUSAL}.", [], ["wrong"], **extra)


class FakeChain:
    """Returns one prepared response per question, and always ranks the right chunk second."""

    def __init__(self, responses: dict[str, SimpleNamespace]) -> None:
        self.responses = responses
        self.vector_store = SimpleNamespace(chunks=list(CHUNKS.values()))
        self.retriever = SimpleNamespace(
            retrieve=lambda query, top_k: ([(CHUNKS["wrong"], 0.9), (CHUNKS["right"], 0.8)], 0.0)
        )

    def answer_question(self, query: str) -> SimpleNamespace:
        return self.responses[query]


def score(answerable: dict[str, SimpleNamespace], negatives: dict[str, SimpleNamespace]) -> dict[str, Any]:
    items = [{"id": q, "query": q, "answerable": True, "evidence": EVIDENCE} for q in answerable]
    items += [{"id": q, "query": q, "answerable": False} for q in negatives]
    return benchmark.run(FakeChain(answerable | negatives), items)


def test_scores_what_the_user_sees_apart_from_what_is_cited():
    report = score(
        {
            "shown": response("Restart: restart the widget.", ["right"], ["right"]),
            "cited only": response("See the runbook.", ["right"], ["right"]),
            "wrong": response("Something else.", ["wrong"], ["right", "wrong"]),
            "refused": refusal(),
        },
        {"negative": refusal(), "answered negative": response("Something else.", ["wrong"], ["wrong"])},
    )
    result = report["end_to_end"]
    assert result["evidence_in_answer"]["n"] == "1/4"
    assert result["correct"]["n"] == "2/4"
    assert result["precision_when_answering"]["n"] == "2/3"
    assert result["false_refusal"]["n"] == "1/4"
    assert result["negative_rejection"]["n"] == "1/2"
    assert result["truthfulness"] == round((1 + 1 - 1 + 0 + 1 - 1) / 6, 3)
    assert report["retrieval"]["recall@1"]["n"] == "0/4"
    assert report["retrieval"]["recall@3"]["n"] == "4/4"
    assert list(result)[0] == "evidence_on_first_page"


def test_folded_passages_do_not_count_as_visible():
    answer = {
        "first": "restart the widget [a.md#right] Something else. [b.md#wrong]",
        "folded": "Something else. [b.md#wrong] restart the widget [a.md#right]",
    }
    report = score({q: response(text, ["right", "wrong"], ["right", "wrong"]) for q, text in answer.items()}, {})
    assert [row["on_first_page"] for row in report["rows"]] == [True, False]
    assert report["end_to_end"]["evidence_in_answer"]["n"] == "2/2"


def test_evidence_that_spans_lines_can_be_scored_correct():
    items = [{"id": "q", "query": "q", "answerable": True, "evidence": "restart\n  the widget"}]
    report = benchmark.run(FakeChain({"q": response("Restart the thing: restart the\nwidget.", ["right"], ["right"])}), items)
    assert report["end_to_end"]["evidence_in_answer"]["n"] == "1/1"
    assert report["end_to_end"]["correct"]["n"] == "1/1"
    assert report["retrieval"]["recall@3"]["n"] == "1/1"


def test_reports_results_by_confidence_band():
    report = score(
        {
            "a": response(EVIDENCE, ["right"], ["right"], confidence="high"),
            "b": response("Something else.", ["wrong"], ["wrong"], confidence="medium"),
            "c": refusal(confidence="low"),
        },
        {"d": response("Something else.", ["wrong"], ["wrong"], confidence="medium")},
    )
    bands = report["by_confidence"]
    assert list(bands) == ["high", "medium", "low"]
    assert bands["high"]["cited_right_passage"]["n"] == "1/1"
    # An answer to an unanswerable question counts against its band
    assert bands["medium"]["cited_right_passage"]["n"] == "0/2"
    assert (bands["low"]["questions"], bands["low"]["answered"]) == (1, 0)


def test_chain_without_medium_confidence_or_related_passages_is_still_scored():
    report = score({"a": response(EVIDENCE, ["right"], ["right"], confidence="high"), "b": refusal()}, {"n": refusal()})
    assert report["by_confidence"]["medium"]["questions"] == 0
    assert report["by_confidence"]["unlabelled"]["questions"] == 2
    assert report["related"]["supported"] is False
    assert report["related"]["evidence_when_wrongly_refused"]["n"] == "0/1"


def test_related_passages_are_reported_but_never_count_as_correct():
    report = score(
        {
            "found": refusal(related=[CHUNKS["wrong"], CHUNKS["right"]]),
            "not found": refusal(related=[CHUNKS["wrong"]]),
            "none offered": refusal(related=[]),
        },
        {"negative": refusal(related=[CHUNKS["wrong"]]), "quiet negative": refusal(related=[])},
    )
    related = report["related"]
    assert related["supported"] is True
    assert related["evidence_when_wrongly_refused"]["n"] == "1/3"
    assert related["shown_when_wrongly_refused"]["n"] == "2/3"
    assert related["shown_when_rightly_refused"]["n"] == "1/2"
    assert report["end_to_end"]["correct"]["n"] == "0/3"
    assert report["end_to_end"]["evidence_in_answer"]["n"] == "0/3"


def test_ci_gate_is_not_weaker_than_when_it_was_introduced():
    original = {"recall@5": 80.0, "correct": 70.0, "negative_rejection": 84.0, "truthfulness": 0.60}
    floors = {metric: floor for (_, metric), floor in benchmark.FLOORS.items()}
    assert all(floors[metric] >= floor for metric, floor in original.items())


def headline_report(**changes: Any) -> dict[str, Any]:
    flags = [True] * 9 + [False]
    report: dict[str, Any] = {
        "split": "blind",
        "dataset_sha256": "first",
        "retrieval": {"recall@5": benchmark.rate(flags), "ndcg@10": 0.8},
        "end_to_end": {
            "evidence_on_first_page": benchmark.rate([True] * 6 + [False] * 4),
            "evidence_in_answer": benchmark.rate([True] * 7 + [False] * 3),
            "correct": benchmark.rate([True] * 8 + [False] * 2),
            "false_refusal": benchmark.rate([True] + [False] * 9),
            "precision_when_answering": benchmark.rate([True] * 8 + [False]),
            "negative_rejection": benchmark.rate(flags),
            "truthfulness": 0.69,
        },
        "latency_ms": {"p50": 400.0, "p95": 1000.0},
    }
    return report | changes


def test_target_table_marks_each_target_met_or_missed():
    table = sync.generate_target_results(headline_report())
    verdicts = {line.split(" | ")[1].strip("*"): line.rsplit(" | ", 1)[1] for line in table.splitlines()[2:]}
    missed = {name for name, verdict in verdicts.items() if "missed" in verdict}
    assert missed == {
        "Evidence visible on the first screen",
        "Evidence anywhere in the answer, folded passages included",
        "Precision when answering",
        "Truthfulness",
        "p95 latency on a laptop",
    }
    assert len(verdicts) == len(sync.TARGETS)


def test_target_table_judges_the_unrounded_rate():
    report = headline_report()
    report["end_to_end"]["negative_rejection"] = {"pct": 90.0, "n": "1799/1999", "ci95": [0, 0]}
    line = next(row for row in sync.generate_target_results(report).splitlines() if "Negative" in row)
    assert "missed" in line


def test_readme_leads_with_what_the_user_sees():
    table = sync.generate_current_results(headline_report(), headline_report())
    assert table.splitlines()[0] == "| Metric | Earlier pipeline | Current pipeline |"
    assert "Evidence visible on the first screen" in table.splitlines()[2]
    assert "| Answered, but cited only other passages | 1/10 | 1/10 |" in table


def test_readme_never_compares_runs_on_different_questions():
    table = sync.generate_current_results(headline_report(dataset_sha256="second"), headline_report())
    assert "Earlier pipeline" not in table


def test_doc_keeps_the_first_blind_result_after_a_newer_run():
    newer = headline_report(split="blind_v2", dataset_sha256="second")
    doc = sync.generate_benchmark_doc(newer, headline_report())
    assert doc.index("bench_blind_v2.json") < doc.index("bench_blind.json")
    assert sync.generate_benchmark_doc(headline_report(), headline_report()).count("###") == 1


def test_only_blind_results_can_be_published(tmp_path, monkeypatch):
    monkeypatch.setattr(sync, "EVALUATION_DIR", tmp_path)
    (tmp_path / "benchmark_report.json").write_text(json.dumps({"split": "test"}), encoding="utf-8")
    with pytest.raises(SystemExit, match="blind"):
        sync.load_report("benchmark_report.json")


def test_benchmark_doc_matches_the_committed_reports():
    results = sync.generate_benchmark_doc(
        sync.load_report("benchmark_report.json"), sync.load_report("benchmark_report_blind_v1.json")
    )
    assert results in sync.BENCHMARK_DOC_PATH.read_text(encoding="utf-8")


def pages_at(source: str) -> list[Path]:
    """The file a question names. Kubernetes pages have moved since, so those are found by name."""
    path = benchmark.ROOT_DIR / source
    if path.exists():
        return [path]
    assert source.startswith("data/public/kubernetes/"), f"{source} is missing"
    return sorted((benchmark.ROOT_DIR / "data/public/kubernetes").rglob(path.name))


def test_second_blind_set_is_valid_locked_and_backed_by_the_corpus():
    path = benchmark.ROOT_DIR / "evaluation" / "bench_blind_v2.json"
    items = json.loads(path.read_text(encoding="utf-8"))
    manifest = json.loads((path.parent / "frozen_dataset_hashes.json").read_text(encoding="utf-8"))
    assert manifest["evaluation/bench_blind_v2.json"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert len({item["id"] for item in items}) == len({item["query"].lower() for item in items}) == 120
    assert sum(item["answerable"] for item in items) == 80
    assert sum(item.get("kind") == "near_domain" for item in items) >= 32
    # Only ids are reported, so a failure does not reveal the questions
    unsupported = [
        item["id"]
        for item in items
        if item["answerable"]
        and not all(
            any(item["evidence"] in page.read_text(encoding="utf-8") for page in pages_at(source))
            for source in item["sources"]
        )
    ]
    unchecked = [item["id"] for item in items if not item["answerable"] and not item["checked"]["files_matching"]]
    # GitLab replaced the sentence this question is about in December 2026. The locked question stays, and now counts as a miss
    assert unsupported == ["bench-blind-v2-006"]
    assert unchecked == []
