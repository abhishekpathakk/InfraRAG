"""Imports Istio's operations pages into data/public/istio/.

Istio's website fills in parts of its pages when it is built. A raw copy of
`kubectl apply -f {{< github_file >}}/samples/addons/kiali.yaml` therefore holds a command that cannot run.
This script fills in the same values as the website and turns the rest of its markup into plain Markdown.
Every page comes from one pinned commit, so a re-run gives the same files.

    python scripts/fetch_istio_docs.py
    python scripts/build_local_index.py          # then rebuild the index
"""

import argparse
import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from scripts.fetch_kubernetes_docs import (  # noqa: E402
    ANCHOR, COMMENT, HIDDEN_BLOCK, MIN_WORDS, SHORTCODE, attributes, body, checkout, front_matter, outside_code,
)

REPOSITORY = "https://github.com/istio/istio.io.git"
COMMIT = "bb21194dc67459ce629fec5b65c565737215a0c3"  # release-1.32 on 24 December 2026
PAGES = "content/en/docs/ops"
CHECKOUT = [f"/{PAGES}/", "/content/en/boilerplates/", "/data/args.yml", "/data/compatibility/"]
LAYOUT_ONLY = {"gloss", "quote", "tabset"}


class PageConverter:
    """Turns website pages into plain Markdown, using the versions and shared paragraphs of the site."""

    def __init__(self, site: Path):
        self.content = site / "content/en"
        settings = (site / "data/args.yml").read_text(encoding="utf-8")
        self.site = dict(re.findall(r'^(\w+): "?([^"\n]+)"?$', settings, re.MULTILINE))
        self.version = self.site["version"]
        support = (site / "data/compatibility/supportStatus.yml").read_text(encoding="utf-8")
        found = re.search(rf'version: "{re.escape(self.version)}".*?\bk8sVersions: \[([^\]]*)\]', support, re.DOTALL)
        if not found:
            raise ValueError(f"supportStatus.yml does not list Istio {self.version}")
        self.kubernetes_versions = found.group(1).replace('"', "")

    def convert(self, page: Path) -> str:
        """The page as plain Markdown, or an empty string when it holds almost no text."""
        source = page.read_text(encoding="utf-8")
        text = outside_code(self._resolve(body(source)), lambda part: ANCHOR.sub(r"\1", COMMENT.sub("", part)))
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
        if len(text.split()) < MIN_WORDS:
            return ""
        path = page.relative_to(self.content).with_suffix("")
        url = "/".join(part for part in path.parts if part not in ("_index", "index"))
        return (
            f"---\ntitle: {front_matter(source, 'title')}\nsource: https://istio.io/v{self.version}/{url}/\n"
            "license: Apache 2.0, The Istio Authors. Changed: website markup turned into plain Markdown.\n"
            f"---\n\n{text}\n"
        )

    def _resolve(self, text: str) -> str:
        return SHORTCODE.sub(self._replace, HIDDEN_BLOCK.sub("", text))

    def _replace(self, tag: re.Match[str]) -> str:
        closing, name = tag.group(1), tag.group(2)
        named, values = attributes(tag.group(3))
        branch = self.site["source_branch_name"]
        if name == "text":
            language = named.get("syntax") or values[0] if not closing else ""
            return f"```{'text' if language == 'plain' else language}"
        if closing or name in LAYOUT_ONLY:
            return ""
        match name:
            case "tip" | "idea" | "warning":
                return f"**{name.capitalize()}:**"
            case "tab":
                return f"**{named['name']}**"
            case "image":
                return named.get("caption") or named.get("title") or named.get("alt", "")
            case "boilerplate":
                shared = self.content / "boilerplates" / f"{values[0]}.md"
                return self._resolve(body(shared.read_text(encoding="utf-8"))).strip()
            case "github_file":
                return f"https://raw.githubusercontent.com/istio/istio/{branch}"
            case "github_tree":
                return f"https://github.com/istio/istio/tree/{branch}"
            case "source_branch_name":
                return branch
            case "istio_version":
                return self.version
            case "istio_full_version":
                return self.site["full_version"]
            case "istio_docker_image":
                return f"docker.io/istio/{values[0]}:{self.version}.0"
            case "k8s_gateway_api_version":
                return self.site[name]
            case "supported_kubernetes_versions":
                return self.kubernetes_versions
            case "istioctl":
                return name
        raise ValueError(f"Unknown page markup: {name}")


def import_pages(site: Path, output: Path) -> int:
    """Replaces `output` with the converted pages and returns how many were written."""
    converter = PageConverter(site)
    pages = {page.relative_to(site / PAGES): converter.convert(page) for page in sorted((site / PAGES).rglob("*.md"))}
    if output.exists():
        shutil.rmtree(output)
    for path, text in pages.items():
        if text:
            (output / path).parent.mkdir(parents=True, exist_ok=True)
            (output / path).write_text(text, encoding="utf-8")
    return sum(map(bool, pages.values()))


def main() -> None:
    parser = argparse.ArgumentParser(description="Import Istio's operations pages.")
    parser.add_argument("--output", type=Path, default=ROOT_DIR / "data/public/istio")
    output = parser.parse_args().output
    with tempfile.TemporaryDirectory() as folder:
        checkout(Path(folder), REPOSITORY, COMMIT, CHECKOUT)
        print(f"Wrote {import_pages(Path(folder), output)} pages to {output}")


if __name__ == "__main__":
    main()
