"""InfraRAG web app: ask a question and read the matching runbook passages."""

import re
import sys
from pathlib import Path

# Add project root to sys.path
ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

import streamlit as st  # noqa: E402

from src.chain import RAGChain, create_chain  # noqa: E402
from src.config import settings  # noqa: E402
from src.generator import is_topic  # noqa: E402
from src.models import Citation, RAGResponse  # noqa: E402

st.set_page_config(page_title="InfraRAG", page_icon=":material/menu_book:", layout="centered")

EXAMPLES = [
    "What causes container exit code 137?",
    "How do I increase storage in RDS?",
    "Docker host has no space left on device",
    "What does the UF flag mean in an Istio 503?",
    "What is a GitLab pipeline?",
    "How does this project work?",
    "How does this project avoid hallucination?",
]
SCOPES = {"All sources": None, "Our runbooks": "internal", "Public docs": "public"}
MATCHES = {
    "high": (st.success, "Strong document match", "Gemini found that these passages answer the question. Check that they fit your system before acting."),
    "medium": (st.warning, "Possible document match", "They may not answer everything you asked. Read them before acting."),
    "low": (st.error, "Not enough evidence", "Nothing in the runbooks answers this question well enough."),
}
RISKY = re.compile(
    r"\b(delete|destroy|drop|prune|purge|rm|reset|reboot|poweroff|shutdown|drain|truncate|restart|terminate)\b|--force\b",
    re.IGNORECASE,
)
CODE = re.compile(r"```.*?```|`[^`\n]+`", re.DOTALL)
CODE_TAG = re.compile(r"\{\{<\s*(?:text\s+(\w+)[^>]*|(/text))\s*>\}\}")
SITE_TAG = re.compile(r"\{\{[<%].*?[%>]\}\}", re.DOTALL)


def plain(text: str) -> str:
    """Escape Markdown, so runbook titles and file names cannot add links, images or formatting."""
    return re.sub(r"([\\`*_{}\[\]()<>#+!|~$:-])", r"\\\1", text.replace("\n", " "))


def split_passages(answer: str, citations: list[Citation]) -> tuple[str, list[str]]:
    """Separates the passages of the best matching page from the others, which are often about something else."""
    first, others, best_path = "", [], None
    for c in sorted(citations, key=lambda c: answer.find(f"[{c.source_file}#{c.chunk_id}]")):
        passage, marker, rest = answer.partition(f"[{c.source_file}#{c.chunk_id}]")
        if not marker:
            continue
        path, answer = c.path or c.source_file, rest
        best_path = best_path or path
        text = f"{passage}\n:gray[Source: {plain(path)}]\n"
        if path == best_path:
            first += text
        else:
            others.append(text)
    return first + answer, others


def readable(answer: str) -> str:
    """Replaces website markup from the Istio pages with Markdown."""
    answer = CODE_TAG.sub(lambda tag: "```" if tag.group(2) else f"```{tag.group(1)}", answer)
    return SITE_TAG.sub("", answer)


def show_passages(passages: list[Citation], chosen_by: str = "") -> None:
    """Lists the matching sections under the file they come from, and how they were chosen if that is given."""
    files: dict[str, list[Citation]] = {}
    for p in passages:
        files.setdefault(p.path or p.source_file, []).append(p)
    for path, sections in files.items():
        best = {s.section_title: s.relevance_score for s in sorted(sections, key=lambda s: s.relevance_score)}
        rows = "\n".join(
            f"- {plain(title)}"
            + (f" :gray[({'chosen by Gemini' if chosen_by == 'gemini' else 'next section' if score < 0.5 else f'match {score:.2f}'})]" if chosen_by else "")
            for title, score in reversed(best.items())
        )
        with st.container(border=True):
            st.markdown(f"**{plain(path)}**\n{rows}")


def get_index_path() -> Path:
    if settings.EMBEDDING_PROVIDER == "local":
        local_dir = settings.CACHE_DIR / "local_bge_small"
        if (local_dir / "chunks.json").exists():
            return local_dir
    return settings.CACHE_DIR


@st.cache_resource
def get_rag_chain() -> RAGChain:
    chain = create_chain()
    index_dir = get_index_path()
    cache_file = index_dir / "chunks.json"
    if cache_file.exists():
        chain.load_index(index_dir)
    else:
        chain.ingest_directory(settings.DATA_DIR)
        chain.save_index(index_dir)
    return chain


def rebuild_index() -> None:
    index_dir = get_index_path()
    fresh = create_chain()  # ingesting into the loaded chain would append duplicates
    fresh.ingest_directory(settings.DATA_DIR)
    fresh.save_index(index_dir)
    get_rag_chain.clear()


def show_sidebar(chain: RAGChain) -> None:
    with st.sidebar:
        st.subheader("About")
        mode = "It quotes them word for word." if settings.USE_MOCK_BEDROCK else "Amazon Bedrock writes the answers."
        st.markdown(f"InfraRAG answers from **{len(chain.vector_store.chunks):,} passages** of runbooks and docs. {mode}")
        st.caption("Built by Abhishek Pathak. Also by Abhishek: [DevOpsWithAI.in](https://www.devopswithai.in/)")
        with st.expander("Maintenance"):
            st.caption("Rebuild after adding or changing a runbook. It can take 20 minutes or more.")
            if st.button("Rebuild index", width="stretch"):
                with st.spinner("Rebuilding the index..."):
                    rebuild_index()
                st.rerun()


def show_response(query: str, response: RAGResponse) -> None:
    box, title, advice = MATCHES[response.confidence]
    if response.confidence == "medium" and response.chosen_by != "gemini":
        title, advice = "Not checked", "Found by search only. These passages match the topic, but may not answer your question."
    box(f"**{title}.** {advice}")
    if is_topic(query):
        st.info(
            "That is a topic, not a question, so these passages may only mention it. Ask what you want "
            "to know, for example: *how do I see why a pod keeps restarting?*"
        )

    if response.citations:
        if response.conflict:
            st.error("**These documents disagree.** Find out which one is current before you act.")
        if RISKY.search("\n".join(CODE.findall(response.answer))):
            st.warning("Some of these commands can delete, restart or reset things. Check that they are meant for your system first.")
        first, others = split_passages(response.answer, response.citations)
        st.markdown(readable(first))
        if others:
            with st.expander(f"More passages ({len(others)})"):
                st.markdown(readable("".join(others)))
        st.subheader("Sources")
        show_passages(response.citations, response.chosen_by)
    elif response.related:
        st.subheader("Closest runbooks (may not answer your question)")
        show_passages(response.related)
    else:
        st.markdown("Try the exact error text or the name of the tool. You can also ask *how does this project work?*")

    with st.expander("Technical details"):
        st.caption(
            f"Took {response.latency_ms:.0f} ms, of which search took {response.retrieval_latency_ms:.0f} ms. "
            f"Passages chosen by {'Google Gemini' if response.chosen_by == 'gemini' else 'the built-in search'}. "
            f"Estimated cost: ${response.estimated_cost_usd:.4f}."
        )
        for chunk in response.retrieved_chunks:
            st.markdown(f"**{plain(chunk.source_file)}:** {plain(chunk.section_title)}")
            st.code(chunk.content, language="markdown", wrap_lines=True)


def use_example() -> None:
    st.session_state.question = st.session_state.example or st.session_state.question
    st.session_state.example = None


def main() -> None:
    st.title("InfraRAG")
    st.markdown("Search the runbooks for an error, a symptom or a how-to.")

    st.session_state.setdefault("question", "")
    query = st.text_input("Your question", key="question", placeholder="Paste an error or describe the problem").strip()
    if settings.PASSAGE_CHOOSER == "gemini":
        st.caption("Questions may be sent to Google Gemini. Do not type passwords or private details.")
    scope = st.segmented_control("Search in", list(SCOPES), default="All sources", required=True)
    if not query:
        st.pills("Or try one of these", EXAMPLES, key="example", on_change=use_example)

    chain = get_rag_chain()
    show_sidebar(chain)
    if query:
        with st.spinner("Searching the runbooks..."):
            response = chain.answer_question(query, type_filter=SCOPES[scope or "All sources"])
        show_response(query, response)


if __name__ == "__main__":
    main()
