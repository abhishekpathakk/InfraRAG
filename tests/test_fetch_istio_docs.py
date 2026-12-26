"""The Istio import fills in what Istio's website fills in, so a quoted command works."""

from pathlib import Path

import pytest

from scripts.fetch_istio_docs import PAGES, PageConverter, import_pages

FILLER = "This sentence is long enough to make the page worth keeping in the index for the test to pass."


@pytest.fixture
def site(tmp_path: Path) -> Path:
    files = {
        "data/args.yml": 'version: "1.32"\nfull_version: "1.32.2"\nsource_branch_name: release-1.32\n',
        "data/compatibility/supportStatus.yml": (
            '- version: "master"\n  k8sVersions: ["1.99"]\n- version: "1.32"\n  k8sVersions: ["1.33", "1.34"]\n'
        ),
        "content/en/boilerplates/alpha.md": "---\n---\n{{< warning >}}\nThis feature is Alpha.\n{{< /warning >}}\n",
    }
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    return tmp_path


def convert(site: Path, text: str) -> str:
    page = site / PAGES / "kiali/index.md"
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text(f"---\ntitle: Kiali\nweight: 3\n---\n{text}\n\n{FILLER}\n", encoding="utf-8")
    return PageConverter(site).convert(page)


def test_a_command_gets_its_whole_address(site):
    text = convert(site, "{{< text bash >}}\n$ kubectl apply -f {{< github_file >}}/samples/addons/kiali.yaml\n{{< /text >}}")
    assert "```bash\n$ kubectl apply -f https://raw.githubusercontent.com/istio/istio/release-1.32/samples/addons/kiali.yaml\n```" in text
    assert text.startswith("---\ntitle: Kiali\nsource: https://istio.io/v1.32/docs/ops/kiali/\nlicense: Apache 2.0")


@pytest.mark.parametrize(
    ("markup", "expected"),
    [
        ("{{< text syntax=yaml snip_id=x >}}\na: 1\n{{< /text >}}", "```yaml\na: 1\n```"),
        ("{{< text plain >}}\nok\n{{< /text  >}}", "```text\nok\n```"),
        ('{{< tabset category-name="x" >}}\n{{< tab name="Helm" category-value="helm" >}}\nUse Helm.\n{{< /tab >}}\n{{< /tabset >}}', "**Helm**\nUse Helm."),
        ('needs a {{< gloss "failure domain" >}}zone{{< /gloss >}} or {{<gloss>}}mesh{{< /gloss >}}', "needs a zone or mesh"),
        ("{{< boilerplate alpha >}}", "**Warning:**\nThis feature is Alpha."),
        ('verify {{< istio_docker_image "pilot" >}} on {{< istio_full_version >}}', "verify docker.io/istio/pilot:1.32.0 on 1.32.2"),
        ("({{< supported_kubernetes_versions >}})", "(1.33, 1.34)"),
        ("{{< mermaid >}}\ngraph LR\n{{< /mermaid >}}\nIn this mode", "\n\nIn this mode"),
    ],
)
def test_markup_becomes_plain_markdown(site, markup, expected):
    text = convert(site, markup)
    assert expected in text and "{{" not in text


def test_unknown_markup_stops_the_import(site):
    with pytest.raises(ValueError, match="surprise"):
        convert(site, "{{< surprise >}}")


def test_pages_without_text_are_left_out_and_old_files_go(site, tmp_path):
    convert(site, "Kiali shows the mesh.")
    (site / PAGES / "_index.md").write_text("---\ntitle: Operations\n---\n", encoding="utf-8")
    output = tmp_path / "out"
    output.mkdir()
    (output / "stale.md").write_text("old", encoding="utf-8")
    assert import_pages(site, output) == 1
    assert [page.relative_to(output).as_posix() for page in output.rglob("*.md")] == ["kiali/index.md"]
