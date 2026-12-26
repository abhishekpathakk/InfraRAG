"""HTML inside a document becomes Markdown, and nothing that only looks like HTML is touched."""

import pytest

from scripts.plain_html import to_markdown

CONTROLS = """<table>
  <caption style="display:none">Baseline policy</caption>
  <tr><th>Control</th><th>Policy</th></tr>
  <tr>
    <td style="white-space: nowrap">HostProcess</td>
    <td>
      <p>Disallowed in the
         baseline policy, see <a href="/docs/pods">Pods</a>.</p>
      <ul><li><code>spec.hostPID</code></li><li>Undefined/nil</li></ul>
    </td>
  </tr>
</table>"""


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("Set <code>hostPID</code> to <strong>false</strong>.", "Set `hostPID` to **false**."),
        ("allows 2<sup>26</sup> bytes", "allows 2^26 bytes"),
        ("## 1. <a name='Steps'></a>Steps", "## 1. Steps"),
        ('see <a href="https://kubernetes.io/" target="_blank">the docs</a>', "see [the docs](https://kubernetes.io/)"),
        ("<details>\n<summary>Full script</summary>\n\n```sh\necho '<b>'\n```\n</details>", "\n**Full script**\n\n```sh\necho '<b>'\n```\n"),
        ("| Plan <br> Watch the metrics | PG13 <br> (new) |", "| Plan; Watch the metrics | PG13 (new) |"),
        ("one &mdash; two, a&#124;b", "one \u2014 two, a\\|b"),
        ("<table><tr><th>Cloud</th><th>Volumes</th></tr><tr><td>AWS</td><td>39</td></tr></table>", "| Cloud | Volumes |\n| --- | --- |\n| AWS | 39 |"),
        (CONTROLS, "**HostProcess**\n\nDisallowed in the baseline policy, see [Pods](/docs/pods).\n\n- `spec.hostPID`\n- Undefined/nil"),
    ],
)
def test_html_becomes_markdown(source, expected):
    assert to_markdown(source) == expected


@pytest.mark.parametrize(
    "text",
    [
        "kubectl drain <node> -n <namespace>, or <your namespace>",
        "Use `<br>` for a break and `&amp;` for an ampersand",
        "```html\n<td><p>kept</p></td>\n\n\n\n&amp;\n```",
        "Two blank lines\n\n\nstay",
    ],
)
def test_placeholders_and_code_are_left_alone(text):
    assert to_markdown(text) == text
