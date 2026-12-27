"""The CLI, web page and Streamlit app: refusals, confidence levels, escaping and the API key."""

import html
import json
import re
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from rich.console import Console

import cli
from src.chunker import FENCE, split_blocks
from src.config import settings
from src.generator import REFUSAL
from src.models import Citation

LABEL = "Closest runbooks (may not answer your question)"
HOSTILE = "<img src=x onerror=alert(1)>[bold]![x](http://example.invalid)"


def _response(confidence: str) -> SimpleNamespace:
    passage = Citation(source_file="gitaly.md", section_title=HOSTILE, chunk_id="gitaly.md-c0", relevance_score=0.4)
    refused = confidence == "low"
    return SimpleNamespace(
        query="q", answer=REFUSAL if refused else "Run `kubectl get pods`.", chosen_by="gemini", conflict=False, confidence=confidence,
        searched_again_for=["gitaly <b>restart</b>"] if refused else [],
        citations=[] if refused else [passage], related=[passage] if refused else [], retrieved_chunks=[],
        latency_ms=1.0, retrieval_latency_ms=1.0, generation_latency_ms=0.0,
        input_tokens=0, output_tokens=0, estimated_cost_usd=0.0,
    )


def _chain(confidence: str) -> SimpleNamespace:
    return SimpleNamespace(
        vector_store=SimpleNamespace(chunks=[1]),
        answer_question=lambda *args, **kwargs: _response(confidence),
    )


SHOWN = {"high": "Strong document match", "medium": "Possible document match", "low": "Not enough evidence"}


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
    document.getElementById("question").value = "q";
    return ask();`)(document, fetch);
  console.log(JSON.stringify({ request, elements }));
})();
"""


def _run_page(data: dict, status: int = 200) -> dict:
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    match = re.search(r"<script>(.*?)</script>", Path("ui/index.html").read_text(encoding="utf-8"), re.DOTALL)
    assert match
    payload = json.dumps({"script": match.group(1), "data": data, "status": status})
    done = subprocess.run(["node", "-e", HARNESS], input=payload, capture_output=True, text=True, timeout=30, check=True)
    return json.loads(done.stdout)


def _api_body(confidence: str) -> dict:
    response = vars(_response(confidence))
    return {**response, "citations": [c.model_dump() for c in response["citations"]],
            "related": [c.model_dump() for c in response["related"]]}


@pytest.mark.parametrize("confidence", ["high", "medium", "low"])
def test_web_page_shows_match_strength_and_escapes_passages(confidence):
    page = _run_page(_api_body(confidence))["elements"]
    assert SHOWN[confidence] in page["notice"]["innerHTML"]
    assert (page["passages-title"]["innerText"] == LABEL) == (confidence == "low")
    assert "gitaly.md" in page["passages"]["innerHTML"]
    assert "<img" not in page["passages"]["innerHTML"]


def test_web_page_renders_runbook_markdown_without_its_html():
    answer = (
        "**Fix**\n\n1. Check `df -h` <script>alert(1)</script>\n\n   ```bash\n   kubectl get pods <name>\n   ```\n\n"
        "```\n$ kubectl get pods -o go-template='{{.items}}'\n```\n\n"
        "[bad](javascript:alert) [docs](https://example.com/a)\n[gitaly.md#gitaly.md-c0]"
    )
    shown = _run_page({**_api_body("high"), "answer": answer})["elements"]["answer"]["innerHTML"]
    assert '<li value="1">Check <code>df -h</code> &lt;script&gt;' in shown
    assert "<pre><code>kubectl get pods &lt;name&gt;</code></pre>" in shown
    assert "<pre><code>$ kubectl get pods -o go-template=&#39;{{.items}}&#39;</code></pre>" in shown  # nothing is cut out of a command
    assert 'href="https://example.com/a"' in shown and 'href="javascript' not in shown
    assert "Source: gitaly.md" in shown and "gitaly.md-c0" not in shown


MARKDOWN = [
    ("**Use `kubectl drain` here**", "<h3>Use <code>kubectl drain</code> here</h3>"),
    ("Some **bold with `code` in it**, *one*, _two_ and __three__.",
     "Some <strong>bold with <code>code</code> in it</strong>, <em>one</em>, <em>two</em> and <strong>three</strong>."),
    ("- a **bold text on\n  two lines**", "<li>a <strong>bold text on two lines</strong></li>"),
    ("[`df`](https://example.com/a_b_c) and [here](../x.md)", '<code>df</code></a> and here</p>'),
    ("[log](https://example.com/?a=(b:!((c:(d:1)))))!", 'href="https://example.com/?a=(b:!((c:(d:1))))"'),
    ("See <https://example.com/a_b>, or https://example.com/c.", 'rel="noopener noreferrer">https://example.com/c</a>.'),
    ("![Alert firing](img/x.png)", "(Picture in the source: Alert firing)"),
    ("> [!warning] Drain it", "<p><strong>Warning:</strong>  Drain it</p>"),
    ("> [!NOTE]\n> Drain it", "<p><strong>Note:</strong> Drain it</p>"),
    ("```sudo iotop -P```\n\nText", "<p><code>sudo iotop -P</code></p><p>Text</p>"),
    ("```\na\n```sql\nb\n```", "<pre><code>a\n```sql\nb</code></pre>"),
    ("Title\n=====\n\nText\n\n---", "<h3>Title</h3><p>Text</p>"),
]
UNCHANGED = ["0 5 * * * and */5 * * * *", "snake_case_name and /var/_data_/x", "*.a.com,*.b.com", "2 * 3 * 4", "a ** b ** c"]


@pytest.mark.parametrize(("text", "html"), [*MARKDOWN, *((text, f"<p>{text}</p>") for text in UNCHANGED)])
def test_web_page_shows_markdown_without_its_signs(text, html):
    assert html in _render([text])[0]


def _render(passages: list[str]) -> list[str]:
    """Runs only the page's Markdown code."""
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    match = re.search(r"<script>(.*?)</script>", Path("ui/index.html").read_text(encoding="utf-8"), re.DOTALL)
    assert match
    harness = HARNESS.partition("let request;")[0] + """
globalThis.fetch = async () => ({ ok: true, json: async () => ({}) });
const markdown = new Function("document", "fetch", input.script + "; return markdown;")(document, fetch);
process.stdout.write(JSON.stringify(input.passages.map(markdown)));
"""
    payload = json.dumps({"script": match.group(1), "passages": passages})
    done = subprocess.run(["node", "-e", harness], input=payload, capture_output=True, text=True, timeout=60, check=True)
    return json.loads(done.stdout)


def _in_order(words: list[str], text: list[str]) -> bool:
    rest = iter(text)
    return all(word in rest for word in words)


def _parts(source: str) -> Iterator[tuple[bool, str]]:
    """Yields (is it code, text), read with the rules of the chunker. Quotes lose their > signs first."""
    for block in split_blocks(source):
        first, *lines = block.split("\n")
        if FENCE.match(first):
            yield True, "\n".join(lines[:-1] if lines and not lines[-1].strip(" `~") else lines)
        elif re.search(r"^\s*>", block, re.MULTILINE):
            yield from _parts(re.sub(r"^\s*> ?", "", block, flags=re.MULTILINE))
        else:
            yield False, block


def test_web_page_loses_no_word_and_changes_no_command_of_any_passage():
    # Not text on the page: names like img.png, the address behind a link, and step numbers, which the browser adds
    hidden = re.compile(r"!\[(?:alt text|ima?ge?\S*)?\]\([^)]*\)|\]\([^\s)]*\)(?=s\b)|\]\(\s*\S*|https?://\S+|^\s*\d+[.)]\s", re.IGNORECASE | re.MULTILINE)
    chunks = json.loads((settings.CACHE_DIR / "local_bge_small/chunks.json").read_text(encoding="utf-8"))
    lost, changed = [], []
    for chunk, page in zip(chunks, _render([chunk["content"] for chunk in chunks]), strict=True):
        parts = list(_parts(chunk["content"]))
        shown = [html.unescape(code) for code in re.findall(r"<pre><code>(.*?)</code></pre>", page, re.DOTALL)]
        if [text.split() for is_code, text in parts if is_code] != [code.split() for code in shown]:
            changed.append(chunk["chunk_id"])
        words = re.findall(r"[^\W_]+", hidden.sub(lambda m: "" if m[0].endswith(")") else " ", "\n\n".join(text for is_code, text in parts if not is_code)).lower())
        if not _in_order(words, re.findall(r"[^\W_]+", html.unescape(re.sub(r"<[^>]*>", " ", re.sub(r"</a>(?=s\b)", "", page))).lower())):
            lost.append(chunk["chunk_id"])
    assert (lost, changed) == ([], [])


@pytest.mark.parametrize(("status", "text"), [(429, "Too many requests"), (500, "not working")])
def test_web_page_explains_a_failed_request(status, text):
    assert text in _run_page({"message": "x"}, status=status)["elements"]["notice"]["innerHTML"]


TWO_PAGES = [
    Citation(source_file=name, section_title="T", chunk_id=chunk, relevance_score=1.0, source="s", path=name, type="public")
    for name, chunk in (("a.md", "1"), ("b.md", "2"), ("a.md", "3"))
]
TWO_PAGES_ANSWER = "Best\n[a.md#1]\n\nOther page\n[b.md#2]\n\nSame page\n[a.md#3]"


def test_web_page_folds_away_passages_from_other_pages():
    body = {**_api_body("high"), "answer": TWO_PAGES_ANSWER, "citations": [c.model_dump() for c in TWO_PAGES]}
    first, more = _run_page(body)["elements"]["answer"]["innerHTML"].split("<details>")
    assert "Best" in first and "Same page" in first and "Other page" not in first
    assert "More passages (1)" in more and "Other page" in more


def test_streamlit_folds_away_passages_from_other_pages():
    response = _response("high")
    response.answer, response.citations = TWO_PAGES_ANSWER, TWO_PAGES
    app = _run_app(lambda *args, **kwargs: response)
    app.text_input[0].set_value("q").run()
    assert not app.exception
    more = next(e for e in app.expander if e.label == "More passages (1)")
    assert "Other page" in more.markdown[0].value
    first = next(m.value for m in app.markdown if "Best" in m.value)
    assert "Same page" in first and "Other page" not in first


def test_web_page_joins_wrapped_list_items_and_links_sources():
    answer = "- first line\n  second line\n\nSource: https://example.com/x\n\nSee [Scale](../README.md#scale)."
    shown = _run_page({**_api_body("high"), "answer": answer})["elements"]["answer"]["innerHTML"]
    assert "<li>first line second line</li>" in shown
    assert '<a href="https://example.com/x"' in shown and "See Scale." in shown


def test_web_page_shows_tables_and_warns_about_risky_commands():
    table = "| Symptom | Fix |\n| --- | --- |\n| `a|b` <img src=x> | restart |\n\nThen wait."
    shown = _run_page({**_api_body("high"), "answer": table})["elements"]["answer"]["innerHTML"]
    assert "<th>Symptom</th><th>Fix</th>" in shown and "---" not in shown
    assert "<td><code>a|b</code> &lt;img src=x&gt;</td><td>restart</td>" in shown
    assert "can delete" not in shown  # only commands count, not prose

    risky = _run_page({**_api_body("high"), "answer": "Run `kubectl delete pod x`."})["elements"]["answer"]["innerHTML"]
    assert "can delete, restart or reset" in risky


@pytest.mark.parametrize("status", [200, 500])
def test_web_page_pigeon_leaves_when_the_search_ends(status):
    page = _run_page(_api_body("high"), status=status)["elements"]
    assert 'class="pigeon"' in page["sky"]["innerHTML"]
    assert page["loading-text"]["innerText"]  # it was shown
    assert page["loading"]["style"]["display"] == "none"


def test_web_page_wakes_the_search_without_using_up_a_question():
    page = Path("ui/index.html").read_text(encoding="utf-8")
    assert "\n    wake();\n" in page and "await fetch(`${API}/health`)" in page
    request = _run_page(_api_body("high"))["request"]
    assert request["url"].endswith("/ask") and json.loads(request["body"]) == {"question": "q"}


def test_web_page_shows_the_visitor_limit():
    limited = _run_page({"error": "Try again in 24 hours."}, status=429)["elements"]["notice"]["innerHTML"]
    assert "Question limit reached" in limited and "Try again in 24 hours." in limited


def test_web_page_and_app_share_examples_and_document_counts():
    page = Path("ui/index.html").read_text(encoding="utf-8")
    app = Path("ui/app.py").read_text(encoding="utf-8")
    examples = re.findall(r"data-example>(.*?)</button>", page)
    assert examples and all(f'"{example}"' in app for example in examples)
    internal, public = (len(list(Path("data", kind).rglob("*.md"))) for kind in ("internal", "public"))
    assert f"{internal + public:,} runbooks" in page and f"{internal} of our own" in page and f"{public:,} public" in page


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


def test_both_apps_use_the_same_words_and_risky_commands():
    page = Path("ui/index.html").read_text(encoding="utf-8")
    app = Path("ui/app.py").read_text(encoding="utf-8")
    pattern = r"\\b\(delete\|[a-z|]+\)\\b\|--force\\b"
    assert re.findall(pattern, page) == re.findall(pattern, app) != []
    for words in ("Strong document match", "Possible document match", "Not enough evidence", "Not checked", "These documents disagree", "can delete, restart or reset things"):
        assert words in page and words in app


def test_both_screens_say_when_an_answer_was_not_checked_or_sources_disagree():
    body = {**_api_body("medium"), "chosen_by": "search", "conflict": True}
    page = _run_page(body)["elements"]
    assert "Not checked" in page["notice"]["innerHTML"]
    assert "These documents disagree" in page["answer"]["innerHTML"]
    assert "disagree" not in _run_page(_api_body("medium"))["elements"]["answer"]["innerHTML"]

    response = _response("medium")
    response.chosen_by, response.conflict = "search", True
    app = _run_app(lambda *args, **kwargs: response)
    app.text_input[0].set_value("q").run()
    assert "Not checked" in app.warning[0].value
    assert "These documents disagree" in app.error[0].value


def test_the_drawing_of_the_pipeline_is_true():
    """Every number on it is read from the code, the documents and the index, so it cannot go stale unnoticed."""
    from src.chooser import MAX_PICKS
    from src.lambda_handlers.visitor_limit import BLOCK_SECONDS, FREE_QUESTIONS
    from src.vector_store import FUSION_DEPTH

    page = " ".join(re.sub(r"<[^>]+>", " ", Path("ui/index.html").read_text(encoding="utf-8")).split())
    passages = len(json.loads((settings.CACHE_DIR / "local_bge_small/chunks.json").read_text(encoding="utf-8")))
    pages = {kind: len(list(Path("data", kind).rglob("*.md"))) for kind in ("internal", "public/kubernetes", "public/gitlab", "public/istio")}
    for fact in (
        f"{passages:,} passages in memory, cut from {sum(pages.values()):,} pages",
        f"Kubernetes {pages['public/kubernetes']} GitLab {pages['public/gitlab']} Istio {pages['public/istio']} Our own {pages['internal']}",
        f"BGE-small embeddings, best {FUSION_DEPTH}",
        f"BM25, best {FUSION_DEPTH}",
        f"best {settings.CHOOSER_CANDIDATES} Score the first {settings.RERANK_CANDIDATES}",
        f"picks up to {MAX_PICKS} that answer the question",
        f"{FREE_QUESTIONS} in {BLOCK_SECONDS // 3600} hours",
    ):
        assert fact in page
