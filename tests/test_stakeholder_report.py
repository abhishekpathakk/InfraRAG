"""
Unit tests for InfraRAG Automated Stakeholder Reporting and AWS SES Dispatcher.
"""

from pathlib import Path
from unittest.mock import MagicMock, patch

from scripts.generate_stakeholder_report import (
    build_stakeholder_digest,
    dispatch_via_ses,
    parse_trivy_report,
    check_sbom_status,
    load_retrieval_metrics,
    parse_coverage_xml,
    render_html_email,
    render_plain_text,
)


def test_build_stakeholder_digest_pass():
    retrieval = {"status": "PASS", "correct_pct": 80.0, "correct_ci": [70.0, 87.0], "refusal_pct": 95.0, "refusal_ci": [84.0, 99.0], "p95_latency_ms": 600.0}
    coverage = {"coverage_pct": 88.5, "status": "PASS"}
    security = {
        "status": "PASS",
        "critical_count": 0,
        "high_count": 0,
        "medium_count": 0,
        "low_count": 0,
        "secrets_found": 0,
        "advisories": [],
    }
    sbom = {"status": "PASS", "generated": True, "format": "CycloneDX JSON"}

    digest = build_stakeholder_digest(
        commit_sha="abcd123",
        retrieval=retrieval,
        coverage=coverage,
        security=security,
        sbom=sbom,
    )

    assert digest["overall_status"] == "PASS"
    assert "ALL SYSTEMS PASS" in digest["overall_badge"]
    assert all(row["verdict"] == "PASS" for row in digest["scorecard"])


def test_build_stakeholder_digest_attention_on_medium_cve():
    retrieval = {"status": "PASS", "correct_pct": 80.0, "correct_ci": [70.0, 87.0], "refusal_pct": 95.0, "refusal_ci": [84.0, 99.0], "p95_latency_ms": 600.0}
    coverage = {"coverage_pct": 85.0, "status": "PASS"}
    security = {
        "status": "ATTENTION",
        "critical_count": 0,
        "high_count": 0,
        "medium_count": 2,
        "low_count": 1,
        "advisories": [
            {
                "id": "CVE-2024-9999",
                "package": "onnxruntime",
                "severity": "MEDIUM",
                "title": "Buffer allocation edge case",
                "fixed_version": "1.21.0",
            }
        ],
    }
    sbom = {"status": "PASS", "generated": True}

    digest = build_stakeholder_digest(
        commit_sha="abcd123",
        retrieval=retrieval,
        coverage=coverage,
        security=security,
        sbom=sbom,
    )

    assert digest["overall_status"] == "ATTENTION"
    assert "REQUIRES ATTENTION" in digest["overall_badge"]
    assert any("CVE-2024-9999" in item for item in digest["attention_items"])


def test_build_stakeholder_digest_failing_on_critical_cve():
    retrieval = {"status": "PASS", "correct_pct": 80.0, "correct_ci": [70.0, 87.0], "refusal_pct": 95.0, "refusal_ci": [84.0, 99.0], "p95_latency_ms": 600.0}
    coverage = {"coverage_pct": 85.0, "status": "PASS"}
    security = {
        "status": "FAILING",
        "critical_count": 1,
        "high_count": 0,
        "medium_count": 0,
        "low_count": 0,
        "advisories": [],
    }
    sbom = {"status": "PASS", "generated": True}

    digest = build_stakeholder_digest(
        commit_sha="abcd123",
        retrieval=retrieval,
        coverage=coverage,
        security=security,
        sbom=sbom,
    )

    assert digest["overall_status"] == "FAILING"
    assert "FAILING CHECKS" in digest["overall_badge"]


def test_render_templates():
    digest = {
        "commit_sha": "test-sha",
        "timestamp": "2026-11-03 12:00:00 UTC",
        "overall_status": "PASS",
        "overall_color": "#38A169",
        "overall_badge": "🟢 ALL SYSTEMS PASS",
        "scorecard": [
            {"category": "Retrieval Top-1", "value": "68.0%", "target": ">= 65%", "verdict": "PASS"}
        ],
        "attention_items": ["[🟢 PASS] Clean bill of health."],
    }

    html = render_html_email(digest)
    assert "<!DOCTYPE html>" in html
    assert "test-sha" in html
    assert "ALL SYSTEMS PASS" in html

    txt = render_plain_text(digest)
    assert "test-sha" in txt
    assert "Retrieval Top-1" in txt


def test_parse_trivy_report_empty(tmp_path: Path):
    res = parse_trivy_report(None)
    assert res["status"] == "NOT RUN"
    assert res["critical_count"] == 0

    dummy_trivy = tmp_path / "trivy.json"
    dummy_trivy.write_text('{"Results": [{"Vulnerabilities": [{"VulnerabilityID": "CVE-1", "PkgName": "pkg", "Severity": "CRITICAL"}]}]}')
    parsed = parse_trivy_report(dummy_trivy)
    assert parsed["status"] == "FAILING"
    assert parsed["critical_count"] == 1


def test_dispatch_via_ses_mock():
    with patch("boto3.client") as mock_boto:
        mock_ses = MagicMock()
        mock_boto.return_value = mock_ses
        mock_ses.send_email.return_value = {"MessageId": "msg-12345"}

        success = dispatch_via_ses(
            html_content="<p>Test</p>",
            text_content="Test",
            sender="sender@example.com",
            recipients=["dest@example.com"],
        )

        assert success is True
        mock_ses.send_email.assert_called_once()


def test_missing_inputs_are_never_reported_as_passing(tmp_path: Path):
    missing = tmp_path / "missing"
    digest = build_stakeholder_digest(
        commit_sha="abc",
        retrieval=load_retrieval_metrics(missing),
        coverage=parse_coverage_xml(missing),
        security=parse_trivy_report(None),
        sbom=check_sbom_status(None),
    )
    assert {row["verdict"] for row in digest["scorecard"]} == {"NOT RUN"}
    assert digest["overall_status"] == "ATTENTION"


def test_trivy_secrets_are_counted(tmp_path: Path):
    report = tmp_path / "trivy.json"
    report.write_text('{"Results": [{"Secrets": [{"RuleID": "aws-access-key-id"}]}]}')
    assert parse_trivy_report(report)["status"] == "FAILING"


def test_html_email_escapes_scanner_text():
    digest = build_stakeholder_digest(
        commit_sha="abc",
        retrieval={"status": "NOT RUN"},
        coverage={"status": "NOT RUN"},
        security={"status": "ATTENTION", "medium_count": 1, "advisories": [{"id": "CVE-1", "title": "<img src=x>"}]},
        sbom={"status": "NOT RUN"},
    )
    html = render_html_email(digest)
    assert "<img" not in html and "&lt;img src=x&gt;" in html
