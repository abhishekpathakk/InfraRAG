"""Unit tests for the InfraRAG MCP server (`src/mcp_server.py`)."""

import io
import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from src.chain import RAGChain
from src.embeddings import MockEmbeddingProvider
from src.generator import MockLLMProvider
from src.mcp_server import handle_jsonrpc_message, search_runbooks, serve_stdio
from src.models import Citation, DocumentChunk
from src.vector_store import InMemoryVectorStore


def _build_test_chain() -> RAGChain:
    emb = MockEmbeddingProvider(dimension=1024)
    store = InMemoryVectorStore(dimension=1024)
    llm = MockLLMProvider()
    chain = RAGChain(
        embedding_provider=emb,
        vector_store=store,
        llm_provider=llm,
        min_relevance_threshold=0.25,
    )
    chunks = [
        DocumentChunk(
            chunk_id="k8s-c1",
            source_file="kubernetes_crashloopbackoff.md",
            section_title="Exit Code 137 (OOMKilled)",
            content="Exit Code 137 means the container exceeded memory limits and was OOMKilled.",
            source="kubernetes",
            path="/Users/dev/RAG/data/internal/kubernetes_crashloopbackoff.md",
            type="internal",
        ),
        DocumentChunk(
            chunk_id="pub-c1",
            source_file="nginx_504.md",
            section_title="Gateway Timeout",
            content="HTTP 504 Gateway Timeout occurs when upstream pods fail to respond in time.",
            source="nginx",
            path="data/public/nginx_504.md",
            type="public",
        ),
    ]
    vectors = emb.embed_batch([c.content for c in chunks])
    store.add_documents(chunks, vectors)
    return chain


def test_mcp_initialize_and_tools_list():
    init_resp = handle_jsonrpc_message({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    assert init_resp is not None
    assert init_resp["result"]["serverInfo"]["name"] == "infrarag-mcp"

    list_resp = handle_jsonrpc_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert list_resp is not None
    tools = list_resp["result"]["tools"]
    assert len(tools) == 1
    assert tools[0]["name"] == "search_runbooks"


def test_search_runbooks_grounded_and_sanitized_paths(monkeypatch):
    monkeypatch.delenv("INFRARAG_API_URL", raising=False)
    chain = _build_test_chain()
    result = search_runbooks(
        question="How do I troubleshoot CrashLoopBackOff with Exit Code 137?",
        type_filter="internal",
        chain=chain,
    )
    assert result["citations"]
    assert all(c["type"] == "internal" for c in result["citations"])
    assert all(c["path"].startswith("data/") for c in result["citations"])
    assert result["metrics"]["estimated_cost_usd"] == 0.0


def test_search_runbooks_out_of_domain_refusal(monkeypatch):
    monkeypatch.delenv("INFRARAG_API_URL", raising=False)
    chain = _build_test_chain()
    result = search_runbooks(question="How do I bake a chocolate cake?", chain=chain)
    assert result["answer"] == "I don't know based on the provided runbooks."
    assert result["citations"] == []


@pytest.mark.parametrize(
    "kwargs",
    [
        {"question": ""},
        {"question": "   "},
        {"question": "x" * 1001},
        {"question": "CrashLoopBackOff", "type_filter": "secret"},
    ],
)
def test_search_runbooks_invalid_inputs(kwargs):
    chain = _build_test_chain()
    with pytest.raises(ValueError):
        search_runbooks(chain=chain, **kwargs)


def test_mcp_tools_call_error_returns_is_error_true():
    chain = _build_test_chain()
    resp = handle_jsonrpc_message(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "search_runbooks", "arguments": {"question": ""}},
        },
        chain=chain,
    )
    assert resp is not None
    assert resp["result"]["isError"] is True


def test_search_runbooks_remote_forwarding(monkeypatch):
    monkeypatch.setenv("INFRARAG_API_URL", "https://example.execute-api.ap-south-1.amazonaws.com")
    monkeypatch.setenv("INFRARAG_API_KEY", "test-key")
    fake_payload = {
        "query": "Exit Code 137",
        "answer": "OOMKilled",
        "confidence": "high",
        "citations": [{"path": "data/internal/kubernetes_crashloopbackoff.md"}],
        "metrics": {"estimated_cost_usd": 0.0},
    }

    class _FakeResp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    with patch(
        "urllib.request.urlopen",
        return_value=_FakeResp(json.dumps(fake_payload).encode("utf-8")),
    ) as mock_open:
        result = search_runbooks(question="Exit Code 137", type_filter="internal")

    assert result["answer"] == "OOMKilled"
    req = mock_open.call_args.args[0]
    assert req.full_url.endswith("/ask")
    assert req.headers.get("X-api-key") == "test-key"


def test_mcp_ping_and_malformed_messages_do_not_crash():
    assert handle_jsonrpc_message({"jsonrpc": "2.0", "id": 1, "method": "ping"})["result"] == {}
    assert handle_jsonrpc_message([1, 2])["error"]["code"] == -32600
    bad_args = {"id": 2, "method": "tools/call", "params": {"name": "search_runbooks", "arguments": [1]}}
    assert handle_jsonrpc_message(bad_args)["error"]["code"] == -32602


def test_mcp_session_survives_input_nested_too_deeply(monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO("[" * 100_000 + '\n{"jsonrpc": "2.0", "id": 1, "method": "ping"}\n'))
    serve_stdio()
    first, second = map(json.loads, capsys.readouterr().out.splitlines())
    assert (first["error"]["code"], second["result"]) == (-32700, {})


def test_mcp_unreachable_remote_is_reported_as_a_tool_error(monkeypatch):
    import urllib.error

    monkeypatch.setenv("INFRARAG_API_URL", "https://example.invalid")
    request = {"id": 3, "method": "tools/call", "params": {"name": "search_runbooks", "arguments": {"question": "q"}}}
    with patch("urllib.request.urlopen", side_effect=urllib.error.URLError("down")):
        assert handle_jsonrpc_message(request)["result"]["isError"] is True


def _remote_reply(payload):
    reply = io.BytesIO(json.dumps(payload).encode("utf-8"))
    return patch("urllib.request.urlopen", return_value=reply)


def test_related_runbooks_are_labelled_as_not_an_answer(monkeypatch):
    monkeypatch.delenv("INFRARAG_API_URL", raising=False)
    chain = _build_test_chain()
    refusal = chain.answer_question("How do I bake a chocolate cake?")
    passage = Citation(source_file="nginx_504.md", section_title="Gateway Timeout", chunk_id="pub-c1")
    stub = SimpleNamespace(**{**refusal.model_dump(), "related": [passage]})
    with patch.object(chain, "answer_question", return_value=stub):
        local = search_runbooks("q", chain=chain)

    monkeypatch.setenv("INFRARAG_API_URL", "https://example.invalid")
    with _remote_reply({"answer": "no", "citations": [], "related": [passage.model_dump()]}):
        remote = search_runbooks("q")
    for result in (local, remote):
        assert result["citations"] == []
        assert result["related"][0]["chunk_id"] == "pub-c1"
        assert result["related_note"] == "Closest runbooks (may not answer your question)"

    with _remote_reply({"answer": "yes"}):  # an API deployed before the field existed
        older = search_runbooks("q")
    assert older["related"] == [] and "related_note" not in older


def test_mcp_remote_reply_that_is_not_an_object_is_a_tool_error(monkeypatch):
    monkeypatch.setenv("INFRARAG_API_URL", "https://example.invalid")
    request = {"id": 4, "method": "tools/call", "params": {"name": "search_runbooks", "arguments": {"question": "q"}}}
    with _remote_reply([1, 2]):
        assert handle_jsonrpc_message(request)["result"]["isError"] is True


def test_mcp_survives_an_unexpected_error():
    def fail(*args, **kwargs):
        raise TypeError("TextInputSequence must be str")  # what the tokenizer says to half a surrogate pair

    chain = SimpleNamespace(vector_store=SimpleNamespace(chunks=[1]), answer_question=fail)
    request = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
               "params": {"name": "search_runbooks", "arguments": {"question": "disk \ud800 full"}}}
    assert handle_jsonrpc_message(request, chain=chain)["result"]["isError"] is True
