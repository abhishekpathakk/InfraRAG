"""The Kubernetes import turns website markup into plain Markdown."""

from pathlib import Path

import pytest

from scripts.fetch_kubernetes_docs import FEATURE_GATES, PageConverter, import_pages

FILLER = "This sentence is long enough to make the page worth keeping in the index for the test to pass."


@pytest.fixture
def site(tmp_path: Path) -> Path:
    files = {
        "hugo.toml": 'latest = "v1.37"\nversion = "v1.37"\n',
        "content/en/docs/reference/glossary/pod.md": (
            "---\ntitle: Pod\nid: pod\n---\n A Pod runs containers.\n\n<!--more-->\n\nIt is the smallest object.\n"
        ),
        "content/en/examples/pods/simple.yaml": "kind: Pod\nmetadata:\n  name: web\n",
        "content/en/includes/task-tutorial-prereqs.md": "You need to have a Kubernetes cluster.\n",
        "content/en/includes/storage.md": "---\nheadless: true\n---\nYou need a {{< glossary_tooltip term_id=\"pod\" >}}.\n",
        f"{FEATURE_GATES}/Sidecars.md": (
            "---\nstages:\n  - stage: alpha \n    defaultValue: false\n    fromVersion: \"1.28\"\n"
            "  - stage: stable\n    defaultValue: true\n    fromVersion: \"1.33\"\n---\n"
        ),
    }
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    return tmp_path


def convert(site: Path, text: str, path: str = "tasks/run/page.md", header: str = "title: A page") -> str:
    page = site / "content/en/docs" / path
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text(f"---\n{header}\n---\n{text}\n\n{FILLER}\n", encoding="utf-8")
    return PageConverter(site).convert(page)


@pytest.mark.parametrize(("markup", "expected"), [
    ('{{< glossary_tooltip text="Pods" term_id="pod" >}}', "Pods"),
    ('{{<glossary_tooltip term_id="Pod">}}', "Pod"),
    ("{{< note >}}\nTake care.\n{{</note>}}", "**Note:**\nTake care."),
    ('{{% heading "prerequisites" %}}', "Before you begin"),
    ("{{< skew currentVersion >}}", "1.37"),
    ('{{< skew currentVersionAddMinor -1 "." >}}', "1.36"),
    ('{{< param "version" >}}', "v1.37"),
    ('{{< feature-state for_k8s_version="v1.29" state="beta" >}}', "**Feature state:** Kubernetes v1.29 [beta]"),
    ('{{< feature-state state="stable" >}}', "**Feature state:** [stable]"),
    (
        '{{< feature-state feature_gate_name="Sidecars" >}}',
        "**Feature state:** Kubernetes v1.33 [stable], on by default (feature gate `Sidecars`)",
    ),
    ('{{< glossary_definition term_id="pod" prepend="In short," >}}', "In short, a Pod runs containers."),
    ('{{< include "storage.md" >}}', "You need a Pod."),
    ('{{% tab name="Linux" %}}\ncurl\n{{% /tab %}}', "**Linux**\ncurl"),
    ('{{< highlight yaml "hl_lines=2" >}}\nkind: Pod\n{{< /highlight >}}', "```yaml\nkind: Pod\n```"),
])
def test_markup_becomes_plain_text(site, markup, expected):
    page = convert(site, markup)
    assert expected in page
    assert "{{<" not in page and "{{%" not in page


def test_example_files_are_shown_inline_with_the_indent_of_their_list(site):
    page = convert(site, '1. Apply it:\n\n   {{% code_sample file="/pods/simple.yaml" %}}')
    assert "   ```yaml\n   kind: Pod\n   metadata:\n     name: web\n   ```" in page


def test_commands_that_look_like_markup_are_kept(site):
    command = "kubectl get pods -o go-template='{{range .items}}{{.metadata.name}}{{end}}'"
    assert command in convert(site, f"```shell\n{command}\n# <!-- not a comment -->\n```")
    assert "<!-- not a comment -->" in convert(site, "```html\n<!-- not a comment -->\n```")


def test_page_furniture_is_removed(site):
    page = convert(site, "\n".join([
        "<!-- overview -->", '{{< include "task-tutorial-prereqs.md" >}}', "{{< comment >}}hidden{{< /comment >}}",
        "## Drain a node {#drain}", "Run kubectl drain.",
        '## {{% heading "whatsnext" %}}', "* Read about [Pods](/docs/pods/).", "### More links", "* Another link.",
        "## Undo", "Run kubectl uncordon.",
    ]))
    assert "## Drain a node\nRun kubectl drain." in page and "Run kubectl uncordon." in page
    assert not any(text in page for text in ("overview", "You need to have", "hidden", "What's next", "link"))


def test_header_keeps_the_title_source_and_licence(site):
    page = convert(site, "Text.", "concepts/pods/_index.md", 'title: "Pods: a guide"\nreviewers:\n- someone')
    assert page.startswith("---\ntitle: Pods: a guide\nsource: https://kubernetes.io/docs/concepts/pods/\nlicense: CC BY 4.0")
    assert "someone" not in page


def test_minimum_version_is_kept(site):
    header = "title: A page\nmin-kubernetes-server-version: v1.30"
    assert "Your Kubernetes server must be version v1.30 or later." in convert(site, "{{< version-check >}}", header=header)


def test_unknown_markup_stops_the_import(site):
    with pytest.raises(ValueError, match="Unknown page markup: brand-new"):
        convert(site, "{{< brand-new >}}")


def test_import_replaces_the_folder_and_skips_empty_pages(site, tmp_path_factory):
    convert(site, "Real content.")
    (site / "content/en/docs/concepts").mkdir(parents=True)
    (site / "content/en/docs/concepts/_index.md").write_text("---\ntitle: Concepts\n---\n", encoding="utf-8")
    output = tmp_path_factory.mktemp("out") / "kubernetes"
    output.mkdir()
    (output / "old.md").write_text("old", encoding="utf-8")
    assert import_pages(site, output) == 1
    assert [path.relative_to(output).as_posix() for path in output.rglob("*.md")] == ["tasks/run/page.md"]


def test_example_docker_logins_become_a_placeholder(site):
    page = convert(site, "```yaml\ndata:\n  .dockerconfigjson: UmVhbGx5IHJlYWxseQ==\ntype: x\n```")
    assert "  .dockerconfigjson: <base64-docker-config>\ntype: x" in page
