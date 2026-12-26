"""Unit tests for questions about the project itself."""

import pytest

from src.about import ABOUT_FILE, about_query, is_vague
from src.chooser import Choice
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
        "when was it built",
        "what problem does it solve",
        "this project is not working",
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
        "it is not working",
        "hey, it's down",
        "it keeps failing",
        "it returns 500",
        "this doesn't work",
        "why does it keep crashing",
        "why is it not working",
        "can you fix it",
        "what is wrong with it",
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


@pytest.mark.parametrize("query", ["This PRD.", "this", "your prd", "this banana split", "it here"])
def test_words_that_ask_nothing_are_vague(query):
    assert is_vague(query)


@pytest.mark.parametrize(
    "query",
    ["who built this", "how does this work", "is it any good", "architecture", "InfraRAG", "this project", "limitations of this project"],
)
def test_real_questions_are_not_vague(query):
    assert not is_vague(query)


@pytest.mark.parametrize(("query", "confidence"), [("This PRD.", "medium"), ("who built this", "high")])
def test_vague_words_are_never_a_strong_match(query, confidence):
    """The rewording "This PRD in the InfraRAG project?" once made a visitor's two words look like a clear question."""

    class AlwaysComplete:
        def choose(self, question, passages):
            return Choice([0], complete=True)

    chain = build_chain([ABOUT], reranker=StubReranker("Python"))
    chain.chooser = AlwaysComplete()
    response = chain.answer_question(query)
    assert (response.confidence, [c.source_file for c in response.citations]) == (confidence, [ABOUT_FILE])


@pytest.mark.parametrize(("score", "routed"), [(0.95, True), (0.5, False)])
def test_the_about_page_must_fit_the_question_well(score, routed):
    """Naming the project in the question raises every score, so an average one says nothing."""

    class Fixed(StubReranker):
        def score(self, query, passages):
            return [score] * len(passages)

    chain = build_chain([ABOUT], reranker=Fixed(""))
    assert bool(chain._about_project("who built this", None)) is routed
