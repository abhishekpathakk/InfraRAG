"""The Lambda handler must return what the local pipeline returns."""

import copy

from scripts.test_parity import TEST_QUESTION, differences, run_handler, run_local
from src.lambda_handlers import ask


def test_handler_matches_the_local_pipeline(monkeypatch):
    monkeypatch.setattr(ask, "_CACHED_CHAIN", None)
    monkeypatch.setenv("INDEX_CACHE_PATH", "index_cache/local_bge_small")
    local = run_local(TEST_QUESTION)

    assert local["citations"][0]["source_file"] in ("kubernetes_crashloopbackoff.md", "kubernetes_oom_killed.md")
    assert differences(local, run_handler(TEST_QUESTION)) == []

    changed = copy.deepcopy(local)
    changed["citations"][0]["relevance_score"] -= 0.1
    assert len(differences(local, changed)) == 1
    assert differences(local, {**local, "citations": local["citations"][1:]})
