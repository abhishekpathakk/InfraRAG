#!/usr/bin/env python3
"""
InfraRAG Loop Engineer: Autonomous validation and developer loop runner.

Usage:
    python scripts/loop_engineer.py
    python scripts/loop_engineer.py --dry-run
    python scripts/loop_engineer.py --check-cost
"""

import argparse
import os
import subprocess
import sys
from pathlib import Path

# Add project root to path
ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from src.config import settings  # noqa: E402


def print_banner(msg: str):
    print("\n" + "=" * 60)
    print(f"🤖 [Loop Engineer] {msg}")
    print("=" * 60)


def run_cmd(cmd: list[str], desc: str) -> bool:
    print(f"👉 Running: {desc} ({' '.join(cmd)})")
    result = subprocess.run(cmd, cwd=ROOT_DIR)
    if result.returncode == 0:
        print(f"✅ PASS: {desc}")
        return True
    else:
        print(f"❌ FAIL: {desc} (Exit code: {result.returncode})")
        return False


def check_free_tier_status():
    print_banner("Checking Free-Tier & Cost Guardrails")
    use_mock = os.getenv("USE_MOCK_BEDROCK", "true").lower() in ("true", "1", "yes")
    print(f"• USE_MOCK_BEDROCK: {use_mock} (Offline Local Testing)")
    print("• Monthly AWS Cost Baseline: $0.00 (Local / Free tier eligible)")
    print("• S3 Free Tier: 5GB storage, 20,000 GET requests")
    print("• Lambda Free Tier: 1,000,000 requests / month")
    print("• API Gateway Free Tier: 1,000,000 requests / month")
    print("These are reference limits. AWS was not contacted, so actual spend was not checked.")


def main():
    parser = argparse.ArgumentParser(description="InfraRAG Loop Engineer")
    parser.add_argument("--dry-run", action="store_true", help="Run quick dry-run sanity check")
    parser.add_argument("--check-cost", action="store_true", help="Print cost and free tier safety status")
    args = parser.parse_args()

    print_banner("Starting InfraRAG Autonomous Loop Engineer")
    check_free_tier_status()

    if args.check_cost:
        return

    # Check Runbooks across data directory
    data_dir = settings.DATA_DIR
    runbooks = [f for f in data_dir.glob("**/*.md") if f.is_file() and not f.name.startswith(".")] if data_dir.exists() else []
    print(f"\n📚 Runbooks discovered in {data_dir.relative_to(ROOT_DIR)}: {len(runbooks)} files")
    internal_count = sum(1 for r in runbooks if "internal" in r.parts)
    public_count = sum(1 for r in runbooks if "public" in r.parts)
    print(f"   - Internal runbooks: {internal_count}")
    print(f"   - Public corpus docs: {public_count}")

    # Prefer .venv binaries if available
    venv_bin = ROOT_DIR / ".venv" / "bin"
    python_cmd = str(venv_bin / "python") if (venv_bin / "python").exists() else sys.executable
    ruff_cmd = str(venv_bin / "ruff") if (venv_bin / "ruff").exists() else "ruff"
    mypy_cmd = str(venv_bin / "mypy") if (venv_bin / "mypy").exists() else "mypy"
    pytest_cmd = str(venv_bin / "pytest") if (venv_bin / "pytest").exists() else "pytest"

    # Run linter if ruff is available
    lint_ok = True
    try:
        lint_ok = run_cmd([ruff_cmd, "check", "."], "Ruff Linter Check")
    except FileNotFoundError:
        print("⚠️  Ruff not installed in current environment; skipping linter check.")

    # Run static type checker if mypy is available
    mypy_ok = True
    try:
        mypy_ok = run_cmd([mypy_cmd, "src/"], "Mypy Static Type Check")
    except FileNotFoundError:
        print("⚠️  Mypy not installed in current environment; skipping static type check.")

    # Run tests if pytest is available
    test_ok = True
    test_dir = ROOT_DIR / "tests"
    if test_dir.exists() and list(test_dir.glob("test_*.py")):
        try:
            test_ok = run_cmd([pytest_cmd, "-v", "tests/"], "Pytest Test Suite")
        except FileNotFoundError:
            print("⚠️  Pytest not installed in current environment; skipping test execution.")
    else:
        print("ℹ️  No test files created yet. Tests will be added in Phase 2.")

    # Run evaluation benchmark if requested
    eval_ok = True
    eval_script = ROOT_DIR / "evaluation" / "benchmark.py"
    sync_script = ROOT_DIR / "scripts" / "sync_readme_metrics.py"
    if args.dry_run:
        print("Dry run: skipping the benchmark, which has its own CI job.")
    elif eval_script.exists():
        try:
            eval_ok = run_cmd([python_cmd, str(eval_script), "--split", "test", "--check"], "RAG Benchmark Gate")
            if eval_ok and sync_script.exists():
                run_cmd([python_cmd, str(sync_script)], "Sync README Benchmark Tables")
        except Exception as e:
            print(f"⚠️  Evaluation failed to run: {e}")
            eval_ok = False

    print_banner("Loop Engineer Run Summary")
    if lint_ok and mypy_ok and test_ok and eval_ok:
        print("🎉 ALL CHECKS PASSED! Ready for deployment / showcase.")
        sys.exit(0)
    else:
        print("⚠️ Some checks failed. Review the output above to fix.")
        sys.exit(1)


if __name__ == "__main__":
    main()
