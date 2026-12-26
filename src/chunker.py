"""Structure-aware Markdown chunker.

Runbooks are mostly commands, YAML and numbered steps, so chunks are assembled from whole
lines and blocks and never re-flowed. Fenced code is kept intact when it fits, and a `#`
comment inside a fence is not treated as a heading.

Sizes are in embedding-model tokens. BGE-small truncates at 512 tokens, so anything larger
would be stored but never searchable.
"""

import re
from collections.abc import Callable, Iterable
from pathlib import Path

from src.models import DocumentChunk

HEADING = re.compile(r"^(#{1,4})\s+(.+?)\s*#*\s*$")
# A line like ```ls -l``` is code inside a text, not the start of a block
FENCE = re.compile(r"^\s*(`{3,}(?=[^`]*$)|~{3,})(.*)$")
FRONT_MATTER = re.compile(r"\A---\s*\n(.*?)\n---\s*(?:\n|\Z)", re.DOTALL)

TokenCounter = Callable[[str], int]


def approximate_tokens(text: str) -> int:
    """Conservative estimate for when no tokenizer is available. Commands and URLs split finely."""
    return max(1, len(text) // 3)


def dedupe_chunks(chunks: Iterable[DocumentChunk]) -> list[DocumentChunk]:
    """Drops chunks whose text already appeared, so copies of a page cannot fill the top-k.

    A chunk is only a duplicate within its own `type`, otherwise a filtered search could lose it.
    """
    unique: dict[tuple[str, str], DocumentChunk] = {}
    for chunk in chunks:
        unique.setdefault((chunk.type, " ".join(chunk.content.split())), chunk)
    return list(unique.values())


def fence_after(line: str, fence: str) -> str:
    """The code mark that is open after this line, by the rules of CommonMark. Empty outside a code block."""
    mark = FENCE.match(line)
    if not mark:
        return fence
    if not fence:
        return mark.group(1)
    closes = mark.group(1).startswith(fence) and not mark.group(2).strip()
    return "" if closes else fence


def split_blocks(text: str) -> list[str]:
    """Groups lines into paragraphs, lists, tables and whole code fences."""
    blocks: list[str] = []
    current: list[str] = []
    fence = ""

    def flush() -> None:
        if any(text.strip() for text in current):
            blocks.append("\n".join(current).strip("\n"))
        current.clear()

    for line in text.split("\n"):
        after = fence_after(line, fence)
        if after and not fence:
            flush()
            current.append(line)
        elif fence and not after:
            current.append(line)
            flush()
        elif not fence and not line.strip():
            flush()
        else:
            current.append(line)
        fence = after
    flush()
    return blocks


class MarkdownChunker:
    """Splits Markdown into heading-scoped chunks of at most `chunk_size` tokens."""

    def __init__(
        self,
        chunk_size: int = 400,
        chunk_overlap: int = 60,
        token_counter: TokenCounter | None = None,
    ):
        if chunk_overlap >= chunk_size:
            raise ValueError("chunk_overlap must be strictly less than chunk_size")
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self.count_tokens = token_counter or approximate_tokens

    def chunk_markdown_file(
        self,
        file_path: Path | str,
        source: str | None = None,
        doc_type: str | None = None,
    ) -> list[DocumentChunk]:
        """Reads a Markdown file and produces chunks with section and source metadata."""
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"Runbook file not found: {file_path}")

        # Corpus-relative paths keep the index portable and avoid leaking host directories
        str_p = path.as_posix()
        if "data/" in str_p:
            path_str = "data/" + str_p.split("data/", 1)[1]
        else:
            path_str = f"data/{path.name}"
        if doc_type is None:
            doc_type = "public" if "public" in path_str else "internal"
        if source is None:
            source = next((s for s in ("kubernetes", "istio", "gitlab") if s in path_str), "internal")

        return self.chunk_text(
            content=path.read_text(encoding="utf-8"),
            source_file=path.name,
            source=source,
            path=path_str,
            doc_type=doc_type,
        )

    def chunk_text(
        self,
        content: str,
        source_file: str,
        source: str = "internal",
        path: str = "",
        doc_type: str = "internal",
    ) -> list[DocumentChunk]:
        """Splits Markdown text into chunks prefixed with their `[Title > Section]` breadcrumb."""
        title, body = self._extract_title(content)
        # Basenames repeat across the corpus (59 files are named index.md), so IDs use the path
        id_prefix = re.sub(r"[\s\[\]#]+", "_", path.removeprefix("data/") or source_file)

        chunks: list[DocumentChunk] = []
        for section, lines in self._sections(body):
            breadcrumb = f"[{title} > {section}]" if title and title != section else f"[{section}]"
            budget = max(1, self.chunk_size - self.count_tokens(breadcrumb))
            for text in self._pack(split_blocks("\n".join(lines)), budget):
                enriched = f"{breadcrumb}\n{text}"
                chunks.append(
                    DocumentChunk(
                        chunk_id=f"{id_prefix}-c{len(chunks)}",
                        source_file=source_file,
                        section_title=section,
                        content=enriched,
                        source=source,
                        path=path,
                        type=doc_type,
                        token_count=self.count_tokens(enriched),
                    )
                )
        return chunks

    @staticmethod
    def _extract_title(content: str) -> tuple[str, str]:
        """Returns (title, body without front matter)."""
        title = ""
        match = FRONT_MATTER.match(content)
        if match:
            content = content[match.end():]
            found = re.search(r"^title:\s*(.+)$", match.group(1), re.MULTILINE)
            title = found.group(1).strip().strip("\"'") if found else ""
        if not title:
            found = re.search(r"\A\s*#\s+(.+)$", content, re.MULTILINE)
            title = found.group(1).strip() if found else ""
        return title, content

    @staticmethod
    def _sections(content: str) -> Iterable[tuple[str, list[str]]]:
        """Yields (heading, lines), ignoring heading-like lines inside code fences."""
        section, fence = "General Overview", ""
        lines: list[str] = []
        for line in content.splitlines():
            after = fence_after(line, fence)
            heading = None if fence or after else HEADING.match(line)
            fence = after
            if heading:
                if any(text.strip() for text in lines):
                    yield section, lines
                section, lines = heading.group(2).strip(), []
            else:
                lines.append(line.rstrip())
        if any(text.strip() for text in lines):
            yield section, lines

    def _pack(self, blocks: list[str], budget: int) -> Iterable[str]:
        """Greedily fills chunks with whole blocks, repeating a short trailing block as overlap."""
        pieces = [piece for block in blocks for piece in self._split_block(block, budget)]
        current: list[str] = []
        for piece in pieces:
            if current and self.count_tokens("\n\n".join([*current, piece])) > budget:
                yield "\n\n".join(current)
                tail = current[-1]
                fits = self.count_tokens(tail) <= self.chunk_overlap
                current = [tail] if fits and self.count_tokens(f"{tail}\n\n{piece}") <= budget else []
            current.append(piece)
        if current:
            yield "\n\n".join(current)

    def _split_block(self, block: str, budget: int) -> list[str]:
        """Splits an oversized block on lines, re-opening code fences; over-long lines split on words."""
        if self.count_tokens(block) <= budget:
            return [block]
        lines = block.split("\n")
        opening = lines[0] if FENCE.match(lines[0]) else ""
        closing = ""
        if opening:
            closing = FENCE.match(opening).group(1)  # type: ignore[union-attr]
            lines = lines[1:-1] if len(lines) > 1 and FENCE.match(lines[-1]) else lines[1:]
            budget = max(1, budget - self.count_tokens(f"{opening}\n\n{closing}"))

        groups: list[list[str]] = [[]]
        for part in (part for line in lines for part in self._split_line(line, budget)):
            if groups[-1] and self.count_tokens("\n".join([*groups[-1], part])) > budget:
                groups.append([])
            groups[-1].append(part)
        texts = ["\n".join(group) for group in groups if any(text.strip() for text in group)]
        return [f"{opening}\n{text}\n{closing}" for text in texts] if opening else texts

    def _split_line(self, line: str, budget: int) -> list[str]:
        if self.count_tokens(line) <= budget:
            return [line]
        middle = len(line) // 2
        cut = line.rfind(" ", 1, middle) if " " in line[1:middle] else middle
        if cut <= 0:
            return [line]
        return self._split_line(line[:cut], budget) + self._split_line(line[cut:].lstrip(), budget)
