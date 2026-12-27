"""
Model Context Protocol (MCP) stdio server for InfraRAG.

Exposes grounded runbook retrieval (`search_runbooks`) to AWS Ops Agent and
compatible MCP clients, supporting both zero-cost local `RAGChain` execution
and optional remote forwarding to the deployed `/ask` HTTP endpoint.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from src.chain import RAGChain, create_chain
from src.config import settings

MAX_QUESTION_LENGTH = 1000
ALLOWED_TYPES = {"internal", "public"}
PROTOCOL_VERSION = "2024-11-05"
RELATED_NOTE = "Closest runbooks (may not answer your question)"

_CACHED_CHAIN: RAGChain | None = None


def _get_local_chain() -> RAGChain:
    """Lazily load and cache the local RAGChain from disk."""
    global _CACHED_CHAIN
    if _CACHED_CHAIN is not None and _CACHED_CHAIN.vector_store.chunks:
        return _CACHED_CHAIN

    chain = create_chain()
    override = os.environ.get("INDEX_CACHE_PATH")
    candidates = [Path(override)] if override else []
    candidates += [Path(settings.CACHE_DIR) / "local_bge_small", Path(settings.CACHE_DIR)]
    for directory in candidates:
        if (directory / "chunks.json").exists():
            chain.load_index(directory)
            break

    _CACHED_CHAIN = chain
    return _CACHED_CHAIN


def _validate_inputs(question: Any, type_filter: Any) -> tuple[str, str | None]:
    """Validate tool arguments matching the HTTP `/ask` contract."""
    if not isinstance(question, str) or not question.strip():
        raise ValueError("Missing or empty 'question' parameter.")
    question_str = question.strip()
    if len(question_str) > MAX_QUESTION_LENGTH:
        raise ValueError(f"Question exceeds maximum length of {MAX_QUESTION_LENGTH} characters.")

    normalized_filter: str | None = None
    if type_filter is not None:
        if not isinstance(type_filter, str):
            raise ValueError("Invalid 'type_filter': expected 'internal' or 'public'.")
        raw = type_filter.lower().strip()
        if raw not in ("", "all", "*"):
            if raw not in ALLOWED_TYPES:
                raise ValueError(
                    f"Invalid 'type_filter'. Allowed values: {sorted(ALLOWED_TYPES)}."
                )
            normalized_filter = raw

    return question_str, normalized_filter


def _forward_remote(
    api_url: str,
    question: str,
    type_filter: str | None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Forward runbook query to deployed InfraRAG `/ask` HTTP endpoint."""
    endpoint = api_url.rstrip("/")
    if not endpoint.endswith("/ask"):
        endpoint = f"{endpoint}/ask"

    payload: dict[str, Any] = {"question": question}
    if type_filter is not None:
        payload["type_filter"] = type_filter

    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["x-api-key"] = api_key

    req = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:  # nosec B310
            result = json.loads(resp.read().decode("utf-8"))
            if not isinstance(result, dict):
                raise ValueError("expected a JSON object")
            return result
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Remote InfraRAG API error ({exc.code}): {body}") from exc
    except (OSError, ValueError) as exc:  # unreachable host, timeout or a non-JSON reply
        raise RuntimeError(f"Remote InfraRAG API unavailable: {exc}") from exc


def _label_related(result: dict[str, Any]) -> dict[str, Any]:
    """Tell the calling agent that related passages are not an answer."""
    result["related"] = result.get("related") or []  # an older deployed API does not send it
    if result["related"]:
        result["related_note"] = RELATED_NOTE
    return result


def search_runbooks(
    question: str,
    type_filter: str | None = None,
    chain: RAGChain | None = None,
) -> dict[str, Any]:
    """Execute grounded runbook retrieval locally or via remote `/ask` endpoint."""
    question_str, normalized_filter = _validate_inputs(question, type_filter)

    remote_url = os.environ.get("INFRARAG_API_URL", "").strip()
    if remote_url and chain is None:
        api_key = os.environ.get("INFRARAG_API_KEY", "").strip() or None
        return _label_related(_forward_remote(remote_url, question_str, normalized_filter, api_key=api_key))

    active_chain = chain or _get_local_chain()
    if not active_chain.vector_store.chunks:
        raise RuntimeError("Local vector index is not initialized.")

    response = active_chain.answer_question(question_str, type_filter=normalized_filter)
    return _label_related({
        "query": response.query,
        "answer": response.answer,
        "confidence": response.confidence,
        "conflict": response.conflict,
        "chosen_by": response.chosen_by,
        "searched_again_for": response.searched_again_for,
        "citations": [c.model_dump() for c in response.citations],
        "related": [c.model_dump() for c in getattr(response, "related", None) or []],
        "metrics": {
            "latency_ms": response.latency_ms,
            "retrieval_latency_ms": response.retrieval_latency_ms,
            "generation_latency_ms": response.generation_latency_ms,
            "input_tokens": response.input_tokens,
            "output_tokens": response.output_tokens,
            "estimated_cost_usd": response.estimated_cost_usd,
        },
    })


TOOL_DEFINITION: dict[str, Any] = {
    "name": "search_runbooks",
    "description": (
        "Search InfraRAG DevOps/SRE runbooks and return a grounded answer with "
        "verifiable corpus-relative citations. Confidence is high (a model judged the answer "
        "complete), medium (check the cited passages before acting) or low (no answer found). "
        "When 'conflict' is true, the cited passages disagree. A low result may list "
        "'related' runbooks: the closest passages, which may not answer the question."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "question": {
                "type": "string",
                "description": "Incident or operational question (1-1000 characters).",
            },
            "type_filter": {
                "type": "string",
                "enum": ["internal", "public"],
                "description": "Optional corpus scope filter ('internal' or 'public').",
            },
        },
        "required": ["question"],
    },
}


def handle_jsonrpc_message(
    message: Any,
    chain: RAGChain | None = None,
) -> dict[str, Any] | None:
    """Process a single MCP JSON-RPC 2.0 request and return the response object (or None for notifications)."""
    if not isinstance(message, dict):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}
    method = message.get("method")
    msg_id = message.get("id")
    params = message.get("params") or {}

    if method == "notifications/initialized" or msg_id is None:
        return None

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "infrarag-mcp", "version": "0.1.0"},
            },
        }

    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}

    if not isinstance(params, dict):
        return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32602, "message": "Invalid params"}}

    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {"tools": [TOOL_DEFINITION]},
        }

    if method == "tools/call":
        tool_name = params.get("name")
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32602, "message": "Invalid arguments"}}
        if tool_name != "search_runbooks":
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "error": {"code": -32601, "message": f"Unknown tool: {tool_name}"},
            }
        try:
            payload = search_runbooks(
                question=arguments.get("question", ""),
                type_filter=arguments.get("type_filter"),
                chain=chain,
            )
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(payload)}],
                    "isError": False,
                },
            }
        except Exception as exc:  # one bad request must not end the session
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps({"error": str(exc)})}],
                    "isError": True,
                },
            }

    return {
        "jsonrpc": "2.0",
        "id": msg_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def serve_stdio() -> None:
    """Run the MCP JSON-RPC 2.0 loop over stdin/stdout."""
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except (json.JSONDecodeError, RecursionError) as exc:  # the second when it is nested too deeply
            err_resp = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            }
            sys.stdout.write(json.dumps(err_resp) + "\n")
            sys.stdout.flush()
            continue

        response = handle_jsonrpc_message(msg)
        if response is not None:
            sys.stdout.write(json.dumps(response) + "\n")
            sys.stdout.flush()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="InfraRAG MCP stdio server for AWS Ops Agent.")
    parser.parse_args(argv)
    serve_stdio()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
