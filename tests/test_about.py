"""Unit tests for questions about the project itself."""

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
        "who made this and what is it for",
        "how does it decide when to say it does not know",
        "does this send my questions to OpenAI",
        "why did my very first search here take so long",
        "why did my first question here take so long",
        "is this using ChatGPT",
        "why did you not use an LLM",
        "why did you choose lambda",
        "what are the limitations",
        "show me the architecture",
    ],
)
def test_questions_about_the_project_are_recognised(query):
    assert "InfraRAG" in (about_query(query) or "")


@pytest.mark.parametrize(
    "query",
    [
        "how does it work with Istio",
        "how do I add a runner to this project in GitLab",
        "how do I delete this project",
        "this project has no runners assigned",
        "What is S3 and when would I use it?",
        "how is a deployment built in kubernetes",
        "what is the architecture of gitaly",
        "why did my pod restart",
        "our search index is red, is it safe to restart",
        "who built this image",
        "what are the limitations of network policies",
    ],
)
def test_other_questions_are_left_alone(query):
    assert about_query(query) is None


def test_about_page_answers_and_the_visitors_words_are_kept():
    chain = build_chain([ABOUT, make_chunk("other", "Python project built for a pod.")], reranker=StubReranker("Python"))
    response = chain.answer_question("who built this")
    assert [c.source_file for c in response.citations] == [ABOUT_FILE]
    assert response.query == "who built this"


def test_question_the_about_page_does_not_answer_falls_back_to_the_normal_search():
    chain = build_chain([ABOUT, make_chunk("gateway", "The site returns 504 when the gateway times out.")], reranker=StubReranker("504"))
    response = chain.answer_question("this site returns 504")
    assert [c.source_file for c in response.citations] == ["gateway.md"]
