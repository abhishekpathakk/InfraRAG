"""The CLI, web page and Streamlit app: refusals, confidence levels, escaping and the API key."""

import json
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from rich.console import Console

import cli
from src.generator import REFUSAL
from src.models import Citation

LABEL = "Closest runbooks (may not answer your question)"
HOSTILE = "<img src=x onerror=alert(1)>[bold]![x](http://example.invalid)"


def _response(confidence: str) -> SimpleNamespace:
    passage = Citation(source_file="gitaly.md", section_title=HOSTILE, chunk_id="gitaly.md-c0", relevance_score=0.4)
    refused = confidence == "low"
    return SimpleNamespace(
        query="q", answer=REFUSAL if refused else "Run `kubectl get pods`.", confidence=confidence,
        citations=[] if refused else [passage], related=[passage] if refused else [], retrieved_chunks=[],
        latency_ms=1.0, retrieval_latency_ms=1.0, generation_latency_ms=0.0,
        input_tokens=0, output_tokens=0, estimated_cost_usd=0.0,
    )


def _chain(confidence: str) -> SimpleNamespace:
    return SimpleNamespace(
        vector_store=SimpleNamespace(chunks=[1]),
        answer_question=lambda *args, **kwargs: _response(confidence),
    )


SHOWN = {"high": "Strong match", "medium": "Possible match", "low": "No answer found"}


@pytest.mark.parametrize("confidence", ["high", "medium", "low"])
def test_cli_shows_match_strength_and_related(confidence):
    with patch.object(cli, "get_chain", return_value=_chain(confidence)), patch.object(cli, "console", Console(width=200)) as console:
        with console.capture() as capture:
            cli.do_ask("q")
    output = capture.get()
    assert SHOWN[confidence] in output
    assert (LABEL in output) == (confidence == "low")
    assert ("Source Citations" in output) == (confidence != "low")
    assert "[bold]" in output  # printed as text, not read as Rich markup


@pytest.mark.parametrize("confidence", ["high", "medium", "low"])
def test_streamlit_app_shows_match_strength_and_related(confidence):
    testing = pytest.importorskip("streamlit.testing.v1", reason="streamlit is an optional extra")
    import streamlit

    streamlit.cache_resource.clear()  # the app caches its chain between runs
    with patch("src.chain.create_chain", return_value=SimpleNamespace(
        **vars(_chain(confidence)), load_index=lambda _: None,
    )):
        app = testing.AppTest.from_file(str(Path("ui/app.py").resolve()), default_timeout=30).run()
        app.text_input[0].set_value("q").run()
    assert not app.exception
    boxes = {"high": app.success, "medium": app.warning, "low": app.error}
    assert SHOWN[confidence] in boxes[confidence][0].value
    assert (LABEL in [s.value for s in app.subheader]) == (confidence == "low")
    passage = next(m.value for m in app.markdown if "gitaly" in m.value)
    assert "![x](" not in passage and "\\<img" in passage


# Just enough DOM to run the page script: elements keep whatever is assigned to them
HARNESS = """
const input = JSON.parse(require("fs").readFileSync(0, "utf8"));
const elements = {};
const make = () => ({ style: {}, value: "", innerHTML: "", innerText: "", className: "",
  classList: { add() {}, remove() {} }, addEventListener() {} });
globalThis.document = { getElementById: id => (elements[id] ??= make()), querySelectorAll: () => [] };
let request;
globalThis.fetch = async (url, options) => {
  request = { url, ...options };
  return { ok: input.status === 200, status: input.status, statusText: "", json: async () => input.data };
};
console.error = () => {};
(async () => {
  await new Function("document", "fetch", input.script + `
    document.getElementById("api-key").value = ${JSON.stringify(input.key)};
    document.getElementById("incident-query").value = "q";
    return executeTriage();`)(document, fetch);
  console.log(JSON.stringify({ request, elements }));
})();
"""


def _run_page(data: dict, status: int = 200, key: str = "") -> dict:
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    match = re.search(r"<script>(.*?)</script>", Path("ui/index.html").read_text(encoding="utf-8"), re.DOTALL)
    assert match
    payload = json.dumps({"script": match.group(1), "data": data, "status": status, "key": key})
    done = subprocess.run(["node", "-e", HARNESS], input=payload, capture_output=True, text=True, timeout=30, check=True)
    return json.loads(done.stdout)


def _api_body(confidence: str) -> dict:
    response = vars(_response(confidence))
    return {**response, "citations": [c.model_dump() for c in response["citations"]],
            "related": [c.model_dump() for c in response["related"]]}


def test_web_page_shows_related_on_a_refusal_and_escapes_it():
    page = _run_page(_api_body("low"))["elements"]
    assert page["related-card"]["style"]["display"] == ""
    assert "gitaly.md" in page["related-container"]["innerHTML"]
    assert "<img" not in page["related-container"]["innerHTML"]
    assert page["triage-confidence-badge"]["innerText"] == "NO ANSWER FOUND"
    assert LABEL in Path("ui/index.html").read_text(encoding="utf-8")


def test_web_page_shows_possible_match_without_related():
    page = _run_page(_api_body("medium"))["elements"]
    assert page["related-card"]["style"]["display"] == "none"
    assert page["triage-confidence-badge"]["innerText"].startswith("POSSIBLE MATCH")
    assert "<img" not in page["evidence-ledger-container"]["innerHTML"]
    assert page["remediation-cmd-body"]["innerText"] == "kubectl get pods"


def test_web_page_never_offers_prose_as_a_command():
    body = {**_api_body("high"), "answer": "Set `memory` at the top of `limits`."}
    assert _run_page(body)["elements"]["remediation-cmd-body"]["innerText"].startswith("# No safe command")


@pytest.mark.parametrize("snippet", [
    "kubectl delete pvc data-0",
    "kubectl delete statefulset db --cascade=orphan",
    "docker system prune -f --volumes",
    "failed to register layer: docker write /usr/lib: no space left on device",
])
def test_web_page_never_offers_data_loss_or_error_text_as_a_command(snippet):
    body = {**_api_body("high"), "answer": f"```bash\n{snippet}\n```\nThen run `kubectl get pvc`."}
    assert _run_page(body)["elements"]["remediation-cmd-body"]["innerText"] == "kubectl get pvc"


def test_web_page_sends_the_typed_key_only_as_a_header():
    run = _run_page(_api_body("high"), key="typed-key")
    assert run["request"]["headers"]["x-api-key"] == "typed-key"
    assert "typed-key" not in run["request"]["url"] + run["request"]["body"]
    assert "x-api-key" not in _run_page(_api_body("high"))["request"]["headers"]
    assert not re.search(r"localStorage|document\.cookie", Path("ui/index.html").read_text(encoding="utf-8"))


def test_web_page_explains_a_rejected_key():
    page = _run_page({"error": "Unauthorized"}, status=401)["elements"]
    assert "enter a valid API key" in page["rca-output-text"]["innerHTML"]


def _run_app(answer_question) -> "AppTest":  # noqa: F821
    testing = pytest.importorskip("streamlit.testing.v1", reason="streamlit is an optional extra")
    import streamlit

    streamlit.cache_resource.clear()
    chain = SimpleNamespace(vector_store=SimpleNamespace(chunks=[1]), answer_question=answer_question, load_index=lambda _: None)
    with patch("src.chain.create_chain", return_value=chain):
        return testing.AppTest.from_file(str(Path("ui/app.py").resolve()), default_timeout=30).run()


def test_streamlit_example_and_source_filter_reach_the_search():
    asked = []

    def answer(query, type_filter=None):
        asked.append((query, type_filter))
        return _response("high")

    app = _run_app(answer)
    assert asked == []  # nothing runs until something is asked
    app.pills(key="example").set_value("How do I increase storage in RDS?").run()
    app.segmented_control[0].set_value("Our runbooks").run()
    assert not app.exception
    assert asked == [("How do I increase storage in RDS?", None), ("How do I increase storage in RDS?", "internal")]


def test_streamlit_turns_istio_site_markup_into_code_blocks():
    response = _response("high")
    response.answer = "Run:\n\n{{< text bash >}}\n$ istioctl proxy-status\n{{< /text >}}\n\n[gitaly.md#gitaly.md-c0]"
    app = _run_app(lambda *args, **kwargs: response)
    app.text_input[0].set_value("q").run()
    shown = next(m.value for m in app.markdown if "proxy-status" in m.value)
    assert "```bash\n$ istioctl proxy-status\n```" in shown
    assert "{{<" not in shown and "Source: gitaly" in shown
