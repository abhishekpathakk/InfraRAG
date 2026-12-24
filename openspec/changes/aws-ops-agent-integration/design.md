# Design

## Context

See `proposal.md` for motivation. InfraRAG currently exposes `RAGChain` (`src/chain.py`) locally via `cli.py` and remotely via AWS Lambda (`src/lambda_handlers/ask.py`) behind API Gateway (`https://37laxodpza.execute-api.ap-south-1.amazonaws.com`). Under `AGENTS.md`, all local development and unit tests must execute at `$0.00` without AWS credentials, and cloud resources must stay strictly within AWS Free Tier unless explicitly opted in.

## Goals / Non-Goals

**Goals:**
- Expose `search_runbooks` over MCP stdio transport so AWS Ops Agent (and local IDEs/CLIs) can query InfraRAG runbooks directly.
- Reuse `RAGChain` and `Citation` sanitization (`eb4f4bb`) without duplicating retrieval or refusal logic.
- Gate all AWS Ops Agent CloudWatch alarms and SNS/webhook hooks behind `enable_ops_agent = false` in Terraform.

**Non-Goals:**
- Modifying the core `POST /ask` Lambda handler or `Dockerfile.lambda` container image (the MCP server runs as a client-side/local or sidecar adapter, keeping Lambda minimal).
- Automatically provisioning an AWS Ops Agent Space via Terraform (AWS Ops Agent Space + GitHub App OAuth are configured in the AWS Console and linked via the SNS/webhook URL).
- Writing back to GitHub repositories from InfraRAG.

## Decisions

### 1. Lightweight `src/mcp_server.py` adapter over `mcp` SDK (with thin JSON-RPC stdio compatibility)
- **Choice:** Implement `src/mcp_server.py` as an adapter in the Adapters layer (per `ARCHITECTURE-SPINE.md` Dependency Direction Invariant) that delegates to `RAGChain.answer_question()` locally or `urllib.request` to `INFRARAG_API_URL/ask` remotely.
- **Alternative considered:** Adding an MCP HTTP endpoint directly inside `src/lambda_handlers/ask.py`. Rejected to avoid bloating the Lambda container image, changing `requirements.lock` for Lambda, or complicating API Gateway routing.

### 2. Two-mode backend (`local` default vs `INFRARAG_API_URL` remote)
- **Choice:** Default to loading the pre-built `index_cache/local_bge_small` in-process (`$0.00`), and forward to `POST {INFRARAG_API_URL}/ask` (with optional `INFRARAG_API_KEY`) when `INFRARAG_API_URL` is set.
- **Rationale:** Satisfies `AGENTS.md` zero-cost local execution and testing while allowing AWS Ops Agent to hit the live AWS deployment when desired.

### 3. Opt-in Terraform gating (`enable_ops_agent = false`)
- **Choice:** Use `count = var.enable_ops_agent ? 1 : 0` on `aws_cloudwatch_metric_alarm` and `aws_sns_topic` in `terraform/main.tf`, plus `ops_agent_webhook_url` (marked `sensitive = true` in `terraform/variables.tf`).
- **Rationale:** AWS Ops Agent is only free during the 2-month Free Tier trial and bills `$0.0083/agent-second` afterward. Defaulting to `false` prevents accidental charges on `terraform apply`.

## Risks / Trade-offs

- **Cold-start latency on local MCP startup** → Pre-loading 7,207 chunks + ONNX model takes ~1–2s once at MCP server process start; lazy-initialize `_CACHED_CHAIN` on first `search_runbooks` call so MCP `initialize`/`tools/list` responds immediately.
- **Webhook secret / URL exposure** → Mark `ops_agent_webhook_url` as `sensitive = true` in Terraform variables and never hardcode webhook tokens in `terraform/` or `.env.example`.
- **Noisy alarms triggering paid Ops Agent runs** → Set conservative evaluation periods (e.g., `evaluation_periods = 2`, `period = 300`) so transient single-request blips don't spawn paid investigations.
