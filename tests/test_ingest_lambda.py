"""The ingest Lambda must never touch the index, and the offline builder must not publish a bad one."""

import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from scripts import build_live_index
from src.config import settings
from src.lambda_handlers import ingest

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("event", [{}, {"file_path": "runbooks/new.md"}, {"s3_key": "runbooks/new.md"}])
def test_ingest_fails_and_leaves_the_index_alone(event, monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "USE_MOCK_BEDROCK", False)
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path / "missing")
    monkeypatch.setenv("EMBEDDING_PROVIDER", "mock")
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "infrarag-ingest")
    s3 = MagicMock()
    with patch("boto3.client", return_value=s3), pytest.raises(RuntimeError, match="index is unchanged"):
        ingest.handler(event, None)
    assert s3.mock_calls == []


def test_ingest_package_runs_without_dependencies(tmp_path):
    """Zips the file Terraform names and calls the handler Terraform names, with no site-packages."""
    main_tf = (ROOT / "terraform/main.tf").read_text(encoding="utf-8")
    source = re.search(r'data "archive_file" "ingest" \{.*?source_file\s*=\s*"\$\{path\.module\}/(.*?)"', main_tf, re.S)
    handler = re.search(r'resource "aws_lambda_function" "ingest" \{.*?handler\s*=\s*"(.*?)"', main_tf, re.S)
    assert source and handler
    module, function = handler.group(1).rsplit(".", 1)
    source_path = ROOT / "terraform" / source.group(1)
    package = tmp_path / "ingest.zip"
    with zipfile.ZipFile(package, "w") as z:
        z.write(source_path, source_path.name)

    code = f"import sys; sys.path.insert(0, {str(package)!r}); import {module} as m; m.{function}({{}}, None)"
    result = subprocess.run([sys.executable, "-I", "-S", "-c", code], capture_output=True, text=True, cwd=tmp_path)
    assert "IngestNotSupportedError" in result.stderr


def run_builder(monkeypatch, data_dir: Path, output_dir: Path, *extra: str) -> None:
    argv = ["build_live_index.py", "--mock", "--data-dir", str(data_dir), "--output-dir", str(output_dir), *extra]
    monkeypatch.setattr(sys, "argv", argv)
    build_live_index.main()


def test_builder_fails_on_an_empty_corpus(monkeypatch, tmp_path):
    with patch("boto3.client") as client, pytest.raises(SystemExit) as error:
        run_builder(monkeypatch, tmp_path, tmp_path / "out", "--upload-s3")
    assert error.value.code == 1
    client.assert_not_called()


def test_builder_re_embeds_an_edited_runbook(monkeypatch, tmp_path):
    data, resumed, fresh = tmp_path / "data", tmp_path / "resumed", tmp_path / "fresh"
    data.mkdir()
    runbook = data / "a.md"
    runbook.write_text("# Disk\n\nClean the docker images to free space on the node.\n", encoding="utf-8")
    run_builder(monkeypatch, data, resumed)
    runbook.write_text("# Disk\n\nRestart postgres and check the replication lag first.\n", encoding="utf-8")
    run_builder(monkeypatch, data, resumed)
    run_builder(monkeypatch, data, fresh)
    assert (resumed / "vectors.npy").read_bytes() == (fresh / "vectors.npy").read_bytes()
    assert json.loads((resumed / "index_metadata.json").read_text())["dimension"] == 1024
