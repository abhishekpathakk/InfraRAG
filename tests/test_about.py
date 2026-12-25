"""Unit tests for questions about the project itself."""

import json
from pathlib import Path

import pytest

from src.about import ABOUT_FILE, about_query
from src.models import DocumentChunk
from tests.test_retrieval_pipeline import StubReranker, build_chain, make_chunk

ABOUT = DocumentChunk(
    chunk_id=f"{ABOUT_FILE}-c0", source_file=ABOUT_FILE, content="InfraRAG was built with Python.", path=f"data/internal/{ABOUT_FILE}"
)


@pytest.mark.parametrize(
    "query",
    [
        "tell me about this project",
        "What is InfraRAG?",
        "who built this",
        "so how does it work?",
        "how is it deployed",
        "is this using ChatGPT",
        "why did you not use an LLM",
        "why did you choose lambda",
        "what are the limitations",
        "show me the architecture",
    ],
)
def test_questions_about_the_project_are_recognised(query):
    assert "InfraRAG project" in (about_query(query) or "")


@pytest.mark.parametrize(
    "query",
    [
        "how does it work with Istio",
        "how is a deployment built in kubernetes",
        "what is the architecture of gitaly",
        "why did my pod restart",
        "who built this image",
        "what are the limitations of network policies",
    ],
)
def test_other_questions_are_left_alone(query):
    assert about_query(query) is None


def test_no_benchmark_question_is_taken_for_one_about_the_project():
    questions = [q["query"] for f in Path("evaluation").glob("bench_*.json") for q in json.loads(f.read_text(encoding="utf-8"))]
    assert questions and not [q for q in questions if about_query(q)]


def test_about_page_answers_and_the_visitors_words_are_kept():
    chain = build_chain([ABOUT, make_chunk("other", "Python project built for a pod.")], reranker=StubReranker("Python"))
    response = chain.answer_question("who built this")
    assert [c.source_file for c in response.citations] == [ABOUT_FILE]
    assert response.query == "who built this"


def test_incident_naming_this_site_falls_back_to_the_normal_search():
    chain = build_chain([ABOUT, make_chunk("gateway", "The site returns 504 when the gateway times out.")], reranker=StubReranker("504"))
    response = chain.answer_question("this site returns 504")
    assert [c.source_file for c in response.citations] == ["gateway.md"]
