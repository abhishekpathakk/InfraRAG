"""Tests for the optional hosted model that chooses passages. Nothing here uses the network."""

import io
import json
import time
import urllib.error

import pytest

from src import chooser as chooser_module
from src.chain import RAGChain
from src.chooser import MAX_QUERY_CHARS, Choice, ChooserChain, GeminiChooser, Reworded, get_chooser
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
    assert choice == Choice(picks, input_tokens=20, output_tokens=3)


def test_request_is_not_stored_and_keeps_the_key_out_of_the_body(google):
    GeminiChooser("secret-key").choose("why did it stop", ["passage text"])
    request, timeout = google.requests[0]
    body = json.loads(request.data)
    assert body["store"] is False
    assert "why did it stop" in body["input"] and "[1] passage text" in body["input"]
    assert "secret-key" not in request.data.decode() + request.full_url
    assert timeout == settings.CHOOSER_TIMEOUT_SECONDS


def test_a_reply_that_drips_in_is_given_up_in_time(monkeypatch):
    """The time limit of a connection starts again with every byte, so it alone would wait for all of them."""

    class Dripping(io.BytesIO):
        def read(self, size=-1):
            time.sleep(0.6)
            return super().read(size)

    monkeypatch.setattr(chooser_module.urllib.request, "urlopen", lambda request, timeout: Dripping(b"{}"))
    started = time.perf_counter()
    assert GeminiChooser("key", timeout=0.1).choose("why", ["a"]) is None
    assert time.perf_counter() - started < 0.5


def test_two_silent_models_leave_time_for_the_search():
    """API Gateway gives up after 30 seconds, and then the visitor gets an error instead of an answer."""
    assert 2 * settings.CHOOSER_TIMEOUT_SECONDS + 5 <= 30
    assert settings.SECOND_SEARCH_START_SECONDS + settings.SECOND_SEARCH_SECONDS + 5 <= 30


def test_missing_token_counts_are_zero(monkeypatch):
    steps = [{"type": "model_output", "content": [{"text": '{"passages": [1]}'}]}]
    for usage in (None, {"total_input_tokens": None, "total_output_tokens": None}):
        reply = json.dumps({"steps": steps, "usage": usage}).encode()
        monkeypatch.setattr(chooser_module.urllib.request, "urlopen", lambda request, timeout, reply=reply: io.BytesIO(reply))
        assert GeminiChooser("key").choose("why", ["a"]) == Choice([0], input_tokens=0, output_tokens=0)


@pytest.mark.parametrize(
    "failure, pause",
    [
        (TimeoutError(), 15),
        (urllib.error.HTTPError("https://x", 429, "quota", {}, io.BytesIO(b"")), 60),
        (urllib.error.HTTPError("https://x", 503, "overloaded", {}, io.BytesIO(b"")), 15),
        (urllib.error.HTTPError("https://x", 404, "model retired", {}, io.BytesIO(b"")), 15),
        ("Sorry, I cannot help", 15),
        ('{"passages": [42]}', 15),
        ('{"other": 1}', 15),
    ],
)
def test_a_failure_returns_none_then_pauses(google, monkeypatch, caplog, failure, pause):
    now = 1000.0
    monkeypatch.setattr(chooser_module.time, "monotonic", lambda: now)
    google.answer = failure
    gemini = GeminiChooser("secret-key")
    assert gemini.choose("why", ["a"]) is None
    assert "secret-key" not in caplog.text

    google.answer = '{"passages": [1]}'
    now += pause - 1
    assert gemini.choose("why", ["a"]) is None  # paused, so nothing is sent
    assert len(google.requests) == 1
    now += 1
    assert gemini.choose("why", ["a"]) == Choice([0], input_tokens=20, output_tokens=3)


def test_off_by_default_even_with_a_key(monkeypatch):
    assert Settings.model_fields["PASSAGE_CHOOSER"].default == "none"
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "key")
    monkeypatch.setattr(settings, "PASSAGE_CHOOSER", "none")
    assert get_chooser() is None
    monkeypatch.setattr(settings, "PASSAGE_CHOOSER", "gemini")
    assert [c._model_id for c in get_chooser().choosers] == [settings.GEMINI_MODEL_ID, settings.GEMINI_BACKUP_MODEL_ID]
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
        self.answer, self.asked, self.words, self.reworded = choose, [], None, []

    def reword(self, question):
        self.reworded.append(question)
        return self.words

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


def pick(word, **judgement):
    return lambda passages: Choice([i for i, text in enumerate(passages) if word in text], input_tokens=20, output_tokens=3, **judgement)


def test_the_choice_replaces_the_ranking_and_is_quoted_word_for_word():
    response, _ = ask({"alpha": 0.99, "beta": 0.3}, pick("beta"))
    assert [c.source_file for c in response.citations] == ["beta.md"]
    assert "restart the pod beta" in response.answer and "alpha" not in response.answer
    assert (response.chosen_by, response.confidence, response.input_tokens) == ("gemini", "medium", 20)
    # A complete answer is "high" even if the reranker rated it low, and an incomplete one never is
    assert ask({"alpha": 0.99, "beta": 0.3}, pick("beta", complete=True))[0].confidence == "high"
    assert ask({"alpha": 0.99, "beta": 0.3}, pick("alpha"))[0].confidence == "medium"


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
    response, chooser = ask({"alpha": 0.00002}, pick("alpha"))
    assert response.answer == REFUSAL and not chooser.asked


def test_a_low_score_alone_does_not_refuse_for_the_model():
    """Symptoms in everyday words score this low although a runbook answers them. 8 of 45 were lost that way."""
    response, chooser = ask({"alpha": 0.0002}, pick("alpha", complete=True))
    assert chooser.asked and response.citations and response.confidence == "high"
    assert ask({"alpha": 0.0002}, None)[0].answer == REFUSAL  # without the model the ranking still decides


@pytest.mark.parametrize("judgement", [{}, {"complete": True, "conflict": True}])
def test_a_low_score_needs_a_complete_answer_or_the_page_is_only_listed(judgement):
    response, _ = ask({"alpha": 0.0002, "beta": 0.0001}, pick("alpha", **judgement))
    assert (response.answer, response.confidence, response.citations) == (REFUSAL, "low", [])
    assert [c.source_file for c in response.related] == ["alpha.md"]
    assert ask({"alpha": 0.05}, pick("alpha", **judgement))[0].confidence == "medium"


def test_judgements_are_read_and_a_conflict_needs_two_passages(google):
    google.answer = '{"passages": [1, 2], "complete": true, "conflict": true}'
    assert GeminiChooser("key").choose("why", ["a", "b"]) == Choice([0, 1], True, True, 20, 3)
    google.answer = '{"passages": [1], "complete": "yes", "conflict": true}'
    assert GeminiChooser("key").choose("why", ["a", "b"]) == Choice([0], False, False, 20, 3)


def test_conflicting_passages_are_both_shown_and_never_high():
    response, _ = ask({"alpha": 0.9, "beta": 0.9}, pick("restart", complete=True, conflict=True))
    assert len(response.citations) == 2 and response.conflict and response.confidence == "medium"


def test_the_backup_model_is_asked_when_the_first_one_fails():
    asked = []

    class Model:
        def __init__(self, name, choice):
            self.name, self.choice = name, choice

        def choose(self, question, passages):
            asked.append(self.name)
            return self.choice

    empty = Choice([])
    assert ChooserChain([Model("first", None), Model("second", empty)]).choose("q", []) is empty
    assert asked == ["first", "second"]
    asked.clear()
    assert ChooserChain([Model("first", empty), Model("second", None)]).choose("q", []) is empty  # a refusal is an answer
    assert asked == ["first"]


def test_the_model_reads_more_passages_than_the_reranker_scores():
    names = {f"n{i:02}": 0.5 for i in range(30)}
    response, chooser = ask(names, lambda passages: Choice([24], complete=True))
    assert len(chooser.asked[0][1]) == settings.CHOOSER_CANDIDATES
    assert len(response.citations) == 1
    assert response.citations[0].relevance_score == 0.0  # not scored
    fallback, _ = ask(names, None)
    assert all(c.relevance_score == 0.5 for c in fallback.citations)


# The second search after a refusal


def ask_twice(second, words=("the beta word",), scores=None, question="restart the pod", first=None, **filters):
    """The model finds nothing in the first list, and `second` chooses from the next one."""
    scores = scores or {"alpha": 0.2, "beta": 0.2}
    provider, store = MockEmbeddingProvider(), InMemoryVectorStore()
    chunks = [
        DocumentChunk(
            chunk_id=f"{name}-c0", source_file=f"{name}.md", path=f"data/{name}.md", content=f"restart the pod {name}",
            type="public" if name == "beta" else "internal",
        )
        for name in scores
    ]
    store.add_documents(chunks, provider.embed_batch([c.content for c in chunks]))
    replies = [first or (lambda passages: Choice([], input_tokens=20, output_tokens=3)), second]
    chooser = Chooser(lambda passages: replies[len(chooser.asked) - 1](passages))
    chooser.words = Reworded(list(words), 7, 2) if words else None
    chain = RAGChain(provider, store, MockLLMProvider(), reranker=Reranker(scores), chooser=chooser)
    return chain.answer_question(question, **filters), chooser


def test_a_refusal_gets_a_second_search_in_other_words():
    response, chooser = ask_twice(pick("beta", complete=True))
    assert [c.source_file for c in response.citations] == ["beta.md"] and "restart the pod beta" in response.answer
    assert (response.confidence, response.chosen_by, response.searched_again_for) == ("high", "gemini", ["the beta word"])
    assert [question for question, _ in chooser.asked] == ["restart the pod"] * 2  # judged by the visitor's own question
    assert (response.input_tokens, response.output_tokens) == (47, 8)  # all three requests
    assert "the beta word" not in response.answer


def test_there_is_only_one_more_search_and_the_refusal_can_stand():
    response, chooser = ask_twice(pick("nothing"))
    assert (response.answer, response.citations, response.searched_again_for) == (REFUSAL, [], ["the beta word"])
    assert len(chooser.asked) == 2 and len(chooser.reworded) == 1


def test_an_answered_question_is_not_searched_again():
    response, chooser = ask_twice(None, first=pick("alpha"))
    assert response.citations and not chooser.reworded and response.searched_again_for == []


@pytest.mark.parametrize("judgement", [{}, {"complete": True, "conflict": True}])
def test_the_second_answer_follows_the_same_rule_as_the_first(judgement):
    low = {"alpha": 0.0002, "beta": 0.0002}
    assert ask_twice(pick("beta", **judgement), scores=low)[0].answer == REFUSAL
    assert ask_twice(pick("beta", **judgement))[0].confidence == "medium"
    assert ask_twice(pick("beta", complete=True), scores=low)[0].confidence == "high"


def test_a_bare_word_gets_one_search():
    response, chooser = ask_twice(pick("beta"), question="restart")
    assert response.answer == REFUSAL and len(chooser.asked) == 1 and not chooser.reworded


def test_the_second_search_keeps_the_filter():
    response, chooser = ask_twice(lambda passages: Choice([0], complete=True), type_filter="internal")
    assert all("alpha" in text for _, passages in chooser.asked for text in passages)
    assert [c.source_file for c in response.citations] == ["alpha.md"]


def test_the_refusal_stands_when_the_second_search_fails(monkeypatch):
    def broken(passages):
        raise RuntimeError

    for response, _ in (ask_twice(broken), ask_twice(lambda passages: None), ask_twice(None, words=None)):
        assert (response.answer, response.chosen_by, response.searched_again_for) == (REFUSAL, "gemini", [])


def test_a_slow_second_search_is_given_up_in_time(monkeypatch):
    def slow(passages):
        time.sleep(1)
        return Choice([0], complete=True)

    monkeypatch.setattr(settings, "SECOND_SEARCH_SECONDS", 0.05)
    start = time.monotonic()
    assert ask_twice(slow)[0].answer == REFUSAL and time.monotonic() - start < 0.9
    monkeypatch.setattr(settings, "SECOND_SEARCH_START_SECONDS", 0.0)
    assert not ask_twice(slow)[1].reworded  # too late to start


def test_reads_the_search_words(google):
    google.answer = json.dumps({"queries": ["  kubeadm\ncerts ", "kubeadm certs", 5, "", "x" * 999, "third"]})
    assert GeminiChooser("key").reword("when do they expire") == Reworded(["kubeadm certs", "x" * MAX_QUERY_CHARS], 20, 3)
    body = json.loads(google.requests[0][0].data)
    assert body["store"] is False and "when do they expire" in body["input"]


@pytest.mark.parametrize("nothing", ['{"queries": []}', '{"queries": [1]}', "{}", "no"])
def test_a_reply_without_search_words_counts_as_a_failure(google, nothing):
    google.answer = nothing
    assert GeminiChooser("key").reword("why") is None


def test_the_backup_model_can_find_the_words_too(google):
    google.answer = urllib.error.HTTPError("url", 429, "quota", {}, None)
    first = GeminiChooser("key")
    assert first.reword("why") is None and first.choose("why", ["a"]) is None
    assert len(google.requests) == 1  # one pause for both

    class Backup:
        def reword(self, question):
            return Reworded(["words"])

    assert ChooserChain([first, Backup()]).reword("why") == Reworded(["words"])


def test_a_passage_about_another_product_leads_to_the_second_search():
    """It used to be thrown away after the point where a second search could start."""
    names = {"nomad": 0.2, "alpha": 0.2}
    response, chooser = ask_twice(pick("nomad", complete=True), scores=names, question="drain the nomad client", first=pick("alpha"))
    assert [c.source_file for c in response.citations] == ["nomad.md"] and len(chooser.reworded) == 1
    refused, chooser = ask_twice(pick("alpha", complete=True), scores=names, question="drain the nomad client", first=pick("alpha"))
    assert (refused.answer, refused.citations) == (REFUSAL, []) and len(chooser.asked) == 2
