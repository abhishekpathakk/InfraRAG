"""Turns HTML inside Markdown pages into plain Markdown.

InfraRAG quotes the text of a document, so a visitor would see the tags themselves: `<td><code>false</code></td>`.
Code is left alone, and so are placeholders such as `<namespace>`, which only look like tags.

    python scripts/plain_html.py data/public/gitlab     # cleans every page of a folder
"""

import html
import re
import sys
from collections.abc import Callable
from pathlib import Path

CODE = re.compile(r"^[ \t]*(`{3,}(?=[^`\n]*$)|~{3,}).*?^[ \t]*\1[ \t]*$|`[^`\n]+`", re.DOTALL | re.MULTILINE)
TABLE = re.compile(r"[ \t]*<table\b[^>]*>(.*?)</table>", re.DOTALL | re.IGNORECASE)
HIDDEN = re.compile(r"<(\w+)[^>]*display:\s*none[^>]*>.*?</\1>", re.DOTALL | re.IGNORECASE)
ROW = re.compile(r"<tr\b[^>]*>(.*?)</tr>", re.DOTALL | re.IGNORECASE)
CELL = re.compile(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", re.DOTALL | re.IGNORECASE)
CAPTION = re.compile(r"<caption\b[^>]*>(.*?)</caption>", re.DOTALL | re.IGNORECASE)
LINK = re.compile(r"""<a\b[^>]*?\bhref=["']?([^"'\s>]+)[^>]*>(.*?)</a>""", re.DOTALL | re.IGNORECASE)
BREAK = re.compile(r"\s*</?br\s*/?>\s*", re.IGNORECASE)
MARKS = {"code": "`", "tt": "`", "b": "**", "strong": "**", "s": "~~", "summary": "**", "p": "\n\n", "ul": "\n\n", "ol": "\n\n", "hr": "\n\n"}
TAG = re.compile(r"<(/?)(a|b|code|details|div|em|hr|i|li|nobr|ol|p|s|small|span|strong|su[bp]|summary|tt|ul)\b[^<>]*>", re.IGNORECASE)
ENTITY = re.compile(r"&(?:#\d+|[a-z]+);", re.IGNORECASE)


def outside_code(text: str, change: Callable[[str], str]) -> str:
    """Applies `change` to everything except code blocks and inline code."""
    parts, last = [], 0
    for block in CODE.finditer(text):
        parts += [change(text[last : block.start()]), block.group()]
        last = block.end()
    return "".join([*parts, change(text[last:])])


def tags(text: str) -> str:
    """Markdown marks in place of tags."""

    def mark(tag: re.Match[str]) -> str:
        closing, name = tag.group(1), tag.group(2).lower()
        if name in ("li", "sup"):  # 2<sup>8</sup> is 2^8, not 28
            return "" if closing else {"li": "\n- ", "sup": "^"}[name]
        return MARKS.get(name, "")

    return TAG.sub(mark, LINK.sub(r"[\2](\1)", text))


def cell(text: str) -> str:
    """The content of a table cell. Line breaks of the source mean nothing in HTML."""
    text = tags(BREAK.sub("\n\n", " ".join(text.split())))
    text = "\n".join(line.strip() for line in html.unescape(text).split("\n"))
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def table(match: re.Match[str]) -> str:
    """A Markdown table when every cell fits on one line. Otherwise a heading and the text of each row."""
    source = HIDDEN.sub("", match.group(1))
    caption = CAPTION.search(source)
    title = f"{cell(caption.group(1))}\n\n" if caption else ""
    rows = [[cell(text) for text in CELL.findall(row)] for row in ROW.findall(source)]
    if not any("\n" in text for row in rows for text in row):
        lines = ["| " + " | ".join(text.replace("|", "\\|") for text in row) + " |" for row in rows]
        return title + "\n".join([lines[0], "|" + " --- |" * len(rows[0]), *lines[1:]])
    names, parts = [text.strip("*") for text in rows[0]], []
    for name, *others in rows[1:]:
        parts.append(f"**{name.strip('*')}**" if "`" not in name else name)
        for column, text in zip(names[1:], others, strict=False):
            start = "" if len(names) == 2 else f"{column}:\n" if text.startswith("- ") else f"{column}: "
            parts += [start + text] if text else []
    return title + "\n\n".join(parts)


def line_break(match: re.Match[str]) -> str:
    """Rows of a Markdown table are one line, so a break becomes a semicolon there."""
    text, end = match.string, match.end()
    if not text[text.rfind("\n", 0, match.start()) + 1 :].lstrip().startswith("|"):
        return "\n"
    return " " if text[end : end + 1] == "(" or text[match.start() - 1] in ".:;,|" else "; "


def to_markdown(text: str) -> str:
    text = TABLE.sub(table, text)

    def change(part: str) -> str:
        plain = tags(BREAK.sub(line_break, HIDDEN.sub("", part)))
        plain = ENTITY.sub(lambda entity: html.unescape(entity.group()).replace("|", "\\|"), plain)
        return part if plain == part else re.sub(r"\n{3,}", "\n\n", plain)

    return outside_code(text, change)


def main() -> None:
    for page in sorted(Path(sys.argv[1]).rglob("*.md")):
        text = page.read_text(encoding="utf-8")
        if (clean := to_markdown(text)) != text:
            page.write_text(clean, encoding="utf-8")
            print(page)


if __name__ == "__main__":
    main()
