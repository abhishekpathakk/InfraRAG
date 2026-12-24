# Tasks

## 1. Runbook MCP Server (`runbook-mcp-server`)

- [x] 1.1 Create `src/mcp_server.py` implementing the MCP stdio server and `search_runbooks(question, type_filter=None)` tool with input validation (non-empty, max 1000 chars, valid `type_filter`), local `RAGChain` zero-cost default, and optional `INFRARAG_API_URL` remote forwarding; verify `python3 -m src.mcp_server --help` or stdio `tools/list` responds cleanly.
- [x] 1.2 Add `tests/test_mcp_server.py` covering valid runbook lookup, `type_filter="internal"`, corpus-relative `data/` citation paths, invalid input rejection, deterministic out-of-domain refusal, and mocked remote `INFRARAG_API_URL` forwarding; verify `.venv/bin/pytest tests/test_mcp_server.py` passes at `$0.00`.

## 2. Opt-in Terraform Ops Agent Alarm Hooks (`ops-agent-alarm-hooks`)

- [x] 2.1 Add `enable_ops_agent` (bool, default `false`) and `ops_agent_webhook_url` (string, default `""`, `sensitive = true`) to `terraform/variables.tf`; verify `terraform -chdir=terraform validate` succeeds.
- [x] 2.2 Add gated `aws_sns_topic.ops_agent_alerts`, `aws_cloudwatch_metric_alarm` resources (Lambda `Errors`, Lambda `Duration`, API Gateway `5XXError`), and conditional `aws_sns_topic_subscription` in `terraform/main.tf` plus `ops_agent_sns_topic_arn` in `terraform/outputs.tf`; verify `terraform -chdir=terraform validate` passes and `terraform -chdir=terraform plan` with defaults creates zero Ops Agent resources.

## 3. Integration & Documentation Verification

- [x] 3.1 Document AWS Ops Agent setup (local MCP config, optional Terraform `enable_ops_agent = true` flag, and 2-month free-trial vs `$0.0083/sec` post-trial cost note) in `README.md` or `docs/`; verify `.venv/bin/pytest tests/ -m "not requires_models and not requires_boto3"` and `.venv/bin/ruff check .` both pass with zero errors.
