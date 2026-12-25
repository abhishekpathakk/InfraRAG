"""Tests for the optional hosted model that chooses passages. Nothing here uses the network."""

import io
import json
import urllib.error

import pytest

from src import chooser as chooser_module
from src.chain import RAGChain
from src.chooser import Choice, GeminiChooser, get_chooser
from src.config import Settings, settings
from src.embeddings import MockEmbeddingProvider
from src.generator import REFUSAL, MockLLMProvider
from src.models import DocumentChunk
from src.vector_store import InMemoryVectorStore


def reply(text: str) -> io.BytesIO:
    steps = [{"type": "thought", "content": [{"text": "{9}"}]}, {"type": "model_output", "content": [{"text": text}]}]
    return io.BytesIO(json.dumps({"steps": steps, "usage": {"total_input_tokens": 20, "total_output_tokens": 3}}).encode())


@pytest.fixture
def google(monkeypatch):
    """Stands in for the network: returns or raises `google.answer` and records the requests."""

    class Google:
        answer: object = '{"passages": [1]}'
        requests: list = []

        def __call__(self, request, timeout):
            self.requests.append((request, timeout))
            if isinstance(self.answer, Exception):
                raise self.answer
            return reply(self.answer)

    fake = Google()
    fake.requests = []
    monkeypatch.setattr(chooser_module.urllib.request, "urlopen", fake)
    return fake


@pytest.mark.parametrize(
    ("text", "picks"),
    [
        ('{"passages": [3, 1]}', [2, 0]),
        ('```json\n{"passages": [2]}\n```', [1]),
        ('{"passages": []}', []),
        ('{"passages": [1, 1, 99, 0, "2", 2, 3, 4]}', [0, 1, 2]),  # repeats, unknown numbers and text are dropped
    ],
)
def test_reads_the_chosen_numbers(google, text, picks):
    google.answer = text
    choice = GeminiChooser("key").choose("why", ["a", "b", "c", "d"])
    assert choice == Choice(picks, 20, 3)


def test_request_is_not_stored_and_keeps_the_key_out_of_the_body(google):
    GeminiChooser("secret-key").choose("why did it stop", ["passage text"])
    request, timeout = google.requests[0]
    body = json.loads(request.data)
    assert body["store"] is False
    assert "why did it stop" in body["input"] and "[1] passage text" in body["input"]
    assert "secret-key" not in request.data.decode() + request.full_url
    assert timeout == settings.CHOOSER_TIMEOUT_SECONDS


@pytest.mark.parametrize(
    "failure",
    [
        TimeoutError(),
        urllib.error.HTTPError("https://x", 429, "quota", {}, io.BytesIO(b"")),
        urllib.error.HTTPError("https://x", 404, "model retired", {}, io.BytesIO(b"")),
        "Sorry, I cannot help",
        '{"passages": [42]}',
        '{"other": 1}',
    ],
)
def test_a_failure_returns_none_then_pauses(google, monkeypatch, caplog, failure):
    now = 1000.0
    monkeypatch.setattr(chooser_module.time, "monotonic", lambda: now)
    google.answer = failure
    gemini = GeminiChooser("secret-key")
    assert gemini.choose("why", ["a"]) is None
    assert "secret-key" not in caplog.text

    google.answer = '{"passages": [1]}'
    assert gemini.choose("why", ["a"]) is None  # paused, so nothing is sent
    assert len(google.requests) == 1
    now += chooser_module.PAUSE_SECONDS
    assert gemini.choose("why", ["a"]) == Choice([0], 20, 3)


def test_off_by_default_even_with_a_key(monkeypatch):
    assert Settings.model_fields["PASSAGE_CHOOSER"].default == "none"
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "key")
    monkeypatch.setattr(settings, "PASSAGE_CHOOSER", "none")
    assert get_chooser() is None
    monkeypatch.setattr(settings, "PASSAGE_CHOOSER", "gemini")
    assert isinstance(get_chooser(), GeminiChooser)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "")
    assert get_chooser() is None


def test_the_key_is_not_in_the_printed_settings():
    assert "secret-key" not in repr(Settings(GEMINI_API_KEY="secret-key"))


class Reranker:
    def __init__(self, scores):
        self.scores = scores

    def score(self, query, passages):
        return [next(value for word, value in self.scores.items() if word in text) for text in passages]


class Chooser:
    def __init__(self, choose):
        self.answer, self.asked = choose, []

    def choose(self, question, passages):
        self.asked.append((question, passages))
        return self.answer(passages) if self.answer else None


def ask(scores, choose, question="restart the pod"):
    provider, store = MockEmbeddingProvider(), InMemoryVectorStore()
    chunks = [
        DocumentChunk(chunk_id=f"{name}-c0", source_file=f"{name}.md", path=f"data/{name}.md", content=f"restart the pod {name}")
        for name in scores
    ]
    store.add_documents(chunks, provider.embed_batch([c.content for c in chunks]))
    chooser = Chooser(choose)
    return RAGChain(provider, store, MockLLMProvider(), reranker=Reranker(scores), chooser=chooser).answer_question(question), chooser


def pick(word):
    return lambda passages: Choice([i for i, text in enumerate(passages) if word in text], 20, 3)


def test_the_choice_replaces_the_ranking_and_is_quoted_word_for_word():
    response, _ = ask({"alpha": 0.99, "beta": 0.3}, pick("beta"))
    assert [c.source_file for c in response.citations] == ["beta.md"]
    assert "restart the pod beta" in response.answer and "alpha" not in response.answer
    assert (response.chosen_by, response.confidence, response.input_tokens) == ("gemini", "medium", 20)
    assert ask({"alpha": 0.99, "beta": 0.3}, pick("alpha"))[0].confidence == "high"


def test_it_can_answer_below_the_threshold_and_refuse_above_it():
    assert ask({"alpha": 0.2}, pick("alpha"))[0].citations
    refused, _ = ask({"alpha": 0.99}, pick("nothing"))
    assert (refused.answer, refused.confidence, refused.chosen_by) == (REFUSAL, "low", "gemini")


def test_without_an_answer_from_the_model_the_ranking_decides():
    response, chooser = ask({"alpha": 0.99, "beta": 0.3}, None)
    assert chooser.asked and response.chosen_by == "search"
    assert response.citations[0].source_file == "alpha.md"
    assert ask({"alpha": 0.3}, None)[0].answer == REFUSAL


def test_off_topic_questions_are_not_sent():
    response, chooser = ask({"alpha": 0.01}, pick("alpha"))
    assert response.answer == REFUSAL and not chooser.asked
