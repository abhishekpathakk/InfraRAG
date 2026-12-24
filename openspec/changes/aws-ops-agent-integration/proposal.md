# Proposal

## Why

AWS Ops Agent (formerly AWS DevOps Agent) can autonomously investigate AWS incidents and correlate them with GitHub commits, but it lacks InfraRAG's private/internal SRE runbooks and cannot query our deployed `infrarag-ask` stack out of the box. Exposing InfraRAG as a Model Context Protocol (MCP) server and adding opt-in CloudWatch alarm hooks lets AWS Ops Agent retrieve cited runbook procedures while preserving InfraRAG's strict zero-cost-by-default (`enable_ops_agent = false`) guardrail.

## What Changes

- Add an MCP server module (`src/mcp_server.py`) exposing a `search_runbooks` tool backed by either the local `RAGChain` (zero-cost) or the deployed `POST /ask` API Gateway endpoint.
- Add opt-in CloudWatch alarms and an SNS topic / webhook subscription path in Terraform (`terraform/variables.tf`, `terraform/main.tf`) gated behind `enable_ops_agent` (default `false`) so no paid AWS Ops Agent investigations ($0.0083/active second after the 2-month free trial) are triggered unless explicitly enabled.
- Add unit tests verifying the MCP tool contract, citation preservation, and zero-cost local execution.

## Capabilities

### New Capabilities
- `runbook-mcp-server`: Exposes grounded runbook retrieval as a standard MCP tool (`search_runbooks`) with corpus `type_filter` support, verifiable citations, and local zero-cost fallback.
- `ops-agent-alarm-hooks`: Provides opt-in Terraform CloudWatch alarms (Lambda errors, duration, API Gateway 5xx) and SNS/webhook notification routing for AWS Ops Agent incident triggers.

### Modified Capabilities
<!-- None: existing /ask API, RAGChain, and Terraform resources remain backwards-compatible. -->

## Impact

- **Code:** New `src/mcp_server.py` adapter and `tests/test_mcp_server.py`.
- **Dependencies:** `mcp` Python SDK in `pyproject.toml`, `requirements.txt`, and `requirements.lock` (or JSON-RPC stdio fallback if kept minimal).
- **Infrastructure:** `terraform/variables.tf`, `terraform/main.tf`, `terraform/outputs.tf` (new `enable_ops_agent` toggle, default `false`).
- **Cost:** `$0.00` locally and `$0.00` in AWS when `enable_ops_agent = false`. When enabled, AWS Ops Agent is free only within the 2-month Free Tier trial limits, then billed at `$0.0083/agent-second`.
