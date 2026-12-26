"""Imports the Kubernetes how-to and concept pages into data/public/kubernetes/.

The pages are written for a website generator, so raw copies are full of markup such as
`{{< note >}}`, and their YAML examples sit in separate files. This script turns them into plain
Markdown with the examples inline. Every page comes from one pinned commit, so a re-run gives
the same files.

    python scripts/fetch_kubernetes_docs.py
    python scripts/build_local_index.py          # then rebuild the index
"""

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from scripts.plain_html import to_markdown  # noqa: E402
from src.chunker import FENCE, FRONT_MATTER, HEADING  # noqa: E402

REPOSITORY = "https://github.com/kubernetes/website.git"
COMMIT = "1c12e12808b6b92492bdbd90be226ffb8407e1cb"  # 27 October 2026
SECTIONS = ("tasks", "concepts")
FEATURE_GATES = "content/en/docs/reference/command-line-tools-reference/feature-gates"
CHECKOUT = [
    *(f"/content/en/docs/{section}/" for section in SECTIONS),
    "/content/en/docs/reference/glossary/",
    f"/{FEATURE_GATES}/",
    "/content/en/examples/",
    "/content/en/includes/",
    "/hugo.toml",
]

SHORTCODE = re.compile(r"\{\{\s*[<%]\s*(/?)\s*([\w-]+)(.*?)/?\s*[%>]\s*\}\}", re.DOTALL)
ATTRIBUTE = re.compile(r"""(?:([\w-]+)\s*=\s*)?(?:"([^"]*)"|'([^']*)'|(\S+))""")
HIDDEN_BLOCK = re.compile(r"\{\{\s*[<%]\s*(comment|mermaid)\b.*?\{\{\s*[<%]\s*/\s*\1\s*[%>]\s*\}\}", re.DOTALL)
CODE = re.compile(r"^[ \t]*(`{3,}(?=[^`\n]*$)|~{3,}).*?^[ \t]*\1[ \t]*$", re.DOTALL | re.MULTILINE)
COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
ANCHOR = re.compile(r"^(#+ .*?)[ \t]*\{#[^}]*\}[ \t]*$", re.MULTILINE)

HEADINGS = {
    "whatsnext": "What's next",
    "prerequisites": "Before you begin",
    "objectives": "Objectives",
    "cleanup": "Cleaning up",
    "seealso": "See also",
}
LINK_LISTS = {"What's next", "See also"}  # sections that only point at other pages
# The same paragraph about needing a cluster, repeated on more than 100 pages
BOILERPLATE = {"task-tutorial-prereqs.md", "task-tutorial-prereqs-node-upgrade.md"}
LAYOUT_ONLY = {
    "alert", "details", "example", "legacy-repos-deprecation", "pageinfo", "table", "tabs", "thirdparty-content",
}
MIN_WORDS = 15


# Made-up Docker logins in the examples look real to secret scanners
EXAMPLE_LOGIN = re.compile(r"(\.dockerconfigjson: )\S[^\n]*")


def front_matter(text: str, key: str) -> str:
    """One value from a page's front matter, or an empty string."""
    block = FRONT_MATTER.match(text)
    found = re.search(rf"^{re.escape(key)}:[ \t]*(\S.*)$", block.group(1), re.MULTILINE) if block else None
    return found.group(1).strip().strip("\"'") if found else ""


def body(text: str) -> str:
    return FRONT_MATTER.sub("", text, count=1)


def outside_code(text: str, change: Callable[[str], str]) -> str:
    """Applies `change` to everything except fenced code."""
    parts, last = [], 0
    for block in CODE.finditer(text):
        parts += [change(text[last : block.start()]), block.group()]
        last = block.end()
    return "".join([*parts, change(text[last:])])


def attributes(text: str) -> tuple[dict[str, str], list[str]]:
    """The settings of a website tag: those with a name, and the others in order."""
    named: dict[str, str] = {}
    values: list[str] = []
    for key, *forms in ATTRIBUTE.findall(text):
        value = next((form for form in forms if form), "")
        if key:
            named[key] = value
        else:
            values.append(value)
    return named, values


def drop_link_lists(text: str) -> str:
    """Removes sections that only list links to other pages."""
    kept: list[str] = []
    fence, skipping = "", 0
    for line in text.split("\n"):
        marker = FENCE.match(line)
        if marker:
            fence = "" if fence and marker.group(1).startswith(fence) else fence or marker.group(1)
        heading = None if fence or marker else HEADING.match(line)
        if heading and (not skipping or len(heading.group(1)) <= skipping):
            skipping = len(heading.group(1)) if heading.group(2) in LINK_LISTS else 0
        if not skipping:
            kept.append(line)
    return "\n".join(kept)


class PageConverter:
    """Turns website pages into plain Markdown, using the site's glossary, examples and versions."""

    def __init__(self, site: Path):
        self.content = site / "content/en"
        self.gates = site / FEATURE_GATES
        found = re.search(r'^version = "v(\d+)\.(\d+)"', (site / "hugo.toml").read_text(encoding="utf-8"), re.MULTILINE)
        if not found:
            raise ValueError("hugo.toml does not state the Kubernetes version")
        self.major, self.minor = found.group(1), int(found.group(2))
        self.glossary: dict[str, str] = {}
        for entry in sorted((self.content / "docs/reference/glossary").glob("*.md")):
            text = entry.read_text(encoding="utf-8")
            self.glossary[front_matter(text, "id").lower() or entry.stem] = text

    def convert(self, page: Path) -> str:
        """The page as plain Markdown, or an empty string when it holds almost no text."""
        source = page.read_text(encoding="utf-8")
        text = self._resolve(body(source), page, front_matter(source, "min-kubernetes-server-version"))
        text = to_markdown(outside_code(text, lambda part: ANCHOR.sub(r"\1", COMMENT.sub("", part))))
        text = re.sub(r"\n{3,}", "\n\n", drop_link_lists(text)).strip()
        text = EXAMPLE_LOGIN.sub(r"\1<base64-docker-config>", text)
        if len(text.split()) < MIN_WORDS:
            return ""
        path = page.relative_to(self.content).with_suffix("")
        url = "/".join(part for part in path.parts if part not in ("_index", "index"))
        return (
            f"---\ntitle: {front_matter(source, 'title')}\nsource: https://kubernetes.io/{url}/\n"
            "license: CC BY 4.0, The Kubernetes Authors. Changed: website markup turned into plain Markdown.\n"
            f"---\n\n{text}\n"
        )

    def _resolve(self, text: str, page: Path, minimum_version: str = "") -> str:
        def replace(match: re.Match[str]) -> str:
            closing, name = match.group(1), match.group(2)
            named, values = attributes(match.group(3))
            if name == "highlight":
                return "```" if closing else f"```{values[0]}"
            if closing or name in LAYOUT_ONLY:
                return "" if closing else named.get("caption") or named.get("summary") or named.get("title", "")
            if name == "version-check":
                return f"Your Kubernetes server must be version {minimum_version} or later." if minimum_version else ""
            if name == "include":
                return self._include(values[0], page)
            if name == "code_sample":
                line = match.string[match.string.rfind("\n", 0, match.start()) + 1 : match.start()]
                return self._example(named["file"]).replace("\n", "\n" + line if not line.strip() else "\n")
            return self._inline(name, named, values)

        return SHORTCODE.sub(replace, HIDDEN_BLOCK.sub("", text))

    def _inline(self, name: str, named: dict[str, str], values: list[str]) -> str:
        match name:
            case "note" | "caution" | "warning":
                return f"**{name.capitalize()}:**"
            case "heading":
                return HEADINGS[values[0]]
            case "tab":
                return f"**{named['name']}**"
            case "glossary_tooltip":
                entry = self.glossary.get(named["term_id"].lower(), "")
                return named.get("text") or front_matter(entry, "title") or named["term_id"]
            case "glossary_definition":
                return self._definition(named)
            case "feature-state":
                return self._feature_state(named)
            case "skew":
                return self._version(values)
            case "param":
                return f"v{self.major}.{self.minor}"
            case "figure":
                return named.get("caption") or named.get("title") or named.get("alt", "")
            case "api-reference":
                return named["page"].rsplit("/", 1)[-1]
            case "relref":
                return values[0]
            case "link":
                return f"[{named['text']}]({named['url']})"
        raise ValueError(f"Unknown page markup: {name}")

    def _include(self, name: str, page: Path) -> str:
        if name in BOILERPLATE:
            return ""
        beside = page.parent / name
        included = beside if beside.is_file() else self.content / "includes" / name
        return self._resolve(body(included.read_text(encoding="utf-8")), included).strip()

    def _example(self, name: str) -> str:
        code = (self.content / "examples" / name.lstrip("/")).read_text(encoding="utf-8").strip("\n")
        return f"```{Path(name).suffix.lstrip('.')}\n{code}\n```"

    def _definition(self, named: dict[str, str]) -> str:
        entry = self.glossary[named["term_id"].lower()]
        short, _, rest = body(entry).partition("<!--more-->")
        text = short.strip() if named.get("length") != "all" else f"{short.strip()}\n\n{rest.strip()}".strip()
        if named.get("prepend"):
            text = f"{named['prepend']} {text[:1].lower()}{text[1:]}"
        return self._resolve(text, self.content / "docs/reference/glossary/index.md")

    def _feature_state(self, named: dict[str, str]) -> str:
        gate = named.get("feature_gate_name")
        if not gate:
            version = f"Kubernetes {named['for_k8s_version']} " if "for_k8s_version" in named else ""
            return f"**Feature state:** {version}[{named['state']}]"
        file = self.gates / f"{gate}.md"
        stages = re.findall(
            r"- stage:\s*(\w+)\s+defaultValue:\s*(\w+)\s+fromVersion:\s*\"?([\d.]+)", file.read_text(encoding="utf-8")
        ) if file.is_file() else []
        if not stages:
            return f"**Feature gate:** `{gate}`"
        stage, default, since = stages[-1]
        state = "on" if default == "true" else "off"
        return f"**Feature state:** Kubernetes v{since} [{stage}], {state} by default (feature gate `{gate}`)"

    def _version(self, values: list[str]) -> str:
        match values[0]:
            case "currentVersion" | "latestVersion":
                return f"{self.major}.{self.minor}"
            case "currentPatchVersion":
                return f"{self.major}.{self.minor}.0"
            case "currentVersionAddMinor":
                return f"{self.major}.{self.minor + int(values[1])}"
        raise ValueError(f"Unknown version markup: {values[0]}")


def checkout(target: Path, repository: str, commit: str, folders: list[str]) -> None:
    """Downloads only the named folders, at the pinned commit."""

    def git(*args: str, stdin: str | None = None) -> None:
        subprocess.run(["git", "-C", str(target), *args], check=True, input=stdin, text=True)

    git("init", "--quiet")
    git("remote", "add", "origin", repository)
    git("sparse-checkout", "set", "--no-cone", "--stdin", stdin="\n".join(folders))
    git("fetch", "--quiet", "--depth", "1", "--filter=blob:none", "origin", commit)
    git("checkout", "--quiet", "FETCH_HEAD")


def import_pages(site: Path, output: Path) -> int:
    """Replaces `output` with the converted pages and returns how many were written."""
    converter = PageConverter(site)
    pages: dict[Path, str] = {}
    for section in SECTIONS:
        for page in sorted((site / "content/en/docs" / section).rglob("*.md")):
            if "included" not in page.parts and (text := converter.convert(page)):
                pages[page.relative_to(site / "content/en/docs")] = text
    if output.exists():
        shutil.rmtree(output)
    for path, text in pages.items():
        (output / path).parent.mkdir(parents=True, exist_ok=True)
        (output / path).write_text(text, encoding="utf-8")
    return len(pages)


def main() -> None:
    parser = argparse.ArgumentParser(description="Import the Kubernetes how-to and concept pages.")
    parser.add_argument("--output", type=Path, default=ROOT_DIR / "data/public/kubernetes")
    output = parser.parse_args().output
    with tempfile.TemporaryDirectory() as folder:
        checkout(Path(folder), REPOSITORY, COMMIT, CHECKOUT)
        print(f"Wrote {import_pages(Path(folder), output)} pages to {output}")


if __name__ == "__main__":
    main()
