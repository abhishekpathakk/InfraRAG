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
]
SCOPES = {"All sources": None, "Our runbooks": "internal", "Public docs": "public"}
MATCHES = {
    "high": (st.success, "Strong match", "Check that the passage answers your question before acting."),
    "medium": (st.warning, "Possible match", "It may be about a different problem. Read the passage first."),
    "low": (st.error, "No answer found", "Nothing in the runbooks matches this question well enough."),
}
CODE_TAG = re.compile(r"\{\{<\s*(?:text\s+(\w+)[^>]*|(/text))\s*>\}\}")
SITE_TAG = re.compile(r"\{\{[<%].*?[%>]\}\}", re.DOTALL)


def plain(text: str) -> str:
    """Escape Markdown, so runbook titles and file names cannot add links, images or formatting."""
    return re.sub(r"([\\`*_{}\[\]()<>#+!|~$:-])", r"\\\1", text.replace("\n", " "))


def readable(answer: str, citations: list[Citation]) -> str:
    """Replace chunk references with file names, and website markup from the Istio pages with Markdown."""
    for c in citations:
        answer = answer.replace(f"[{c.source_file}#{c.chunk_id}]", f"\n:gray[Source: {plain(c.path or c.source_file)}]\n")
    answer = CODE_TAG.sub(lambda tag: "```" if tag.group(2) else f"```{tag.group(1)}", answer)
    return SITE_TAG.sub("", answer)


def show_passages(passages: list[Citation]) -> None:
    """Lists the matching sections under the file they come from."""
    files: dict[str, list[Citation]] = {}
    for p in passages:
        files.setdefault(p.path or p.source_file, []).append(p)
    for path, sections in files.items():
        best = {s.section_title: s.relevance_score for s in sorted(sections, key=lambda s: s.relevance_score)}
        rows = "\n".join(
            f"- {plain(title)} :gray[(match {score:.2f})]" for title, score in reversed(best.items())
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
        st.caption("Built by Abhishek Pathak")
        with st.expander("Maintenance"):
            st.caption("Rebuild after adding or changing a runbook. It can take 20 minutes or more.")
            if st.button("Rebuild index", width="stretch"):
                with st.spinner("Rebuilding the index..."):
                    rebuild_index()
                st.rerun()


def show_response(query: str, response: RAGResponse) -> None:
    box, title, advice = MATCHES[response.confidence]
    box(f"**{title}.** {advice}")
    if is_topic(query):
        st.info(
            "That is a topic, not a question, so these passages may only mention it. Ask what you want "
            "to know, for example: *how do I see why a pod keeps restarting?*"
        )

    if response.citations:
        st.markdown(readable(response.answer, response.citations))
        st.subheader("Sources")
        show_passages(response.citations)
    elif response.related:
        st.subheader("Closest runbooks (may not answer your question)")
        show_passages(response.related)
    else:
        st.markdown("Try the exact error text or the name of the tool.")

    with st.expander("Technical details"):
        st.caption(
            f"Took {response.latency_ms:.0f} ms, of which search took {response.retrieval_latency_ms:.0f} ms. "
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
