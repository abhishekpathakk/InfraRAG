# AWS Ops Agent Integration (formerly AWS DevOps Agent)

InfraRAG integrates with **AWS Ops Agent** in two ways while preserving our strict **$0.00 default cost** invariant:

1. **Runbook MCP Server (`src/mcp_server.py`)**: Exposes `search_runbooks(question, type_filter)` over MCP stdio so AWS Ops Agent (or any local MCP client) can query InfraRAG's runbook corpus with verifiable `data/` citations.
2. **Opt-in CloudWatch Alarm Hooks (`terraform/main.tf`)**: Provisions CloudWatch alarms (`infrarag-ask` Errors, Duration, and API Gateway `5xx`) routed to an SNS topic and optional HTTPS webhook when `enable_ops_agent = true`.

---

## 1. Local Zero-Cost MCP Configuration ($0.00)

By default (`INFRARAG_API_URL` unset), `src/mcp_server.py` runs in-process against the local `index_cache/local_bge_small` index with `USE_MOCK_BEDROCK=true` at **$0.00**:

```json
{
  "mcpServers": {
    "infrarag-runbooks": {
      "command": ".venv/bin/python",
      "args": ["-m", "src.mcp_server"]
    }
  }
}
```

To forward MCP queries to your deployed AWS Lambda endpoint instead, set:
- `INFRARAG_API_URL=https://37laxodpza.execute-api.ap-south-1.amazonaws.com`
- `INFRARAG_API_KEY=<optional-api-key>`

---

## 2. Opt-in Terraform Alarm Hooks (`enable_ops_agent`)

All AWS Ops Agent alarms and SNS resources are **disabled by default** (`enable_ops_agent = false`).

To enable them:

```bash
terraform -chdir=terraform apply \
  -var="enable_ops_agent=true" \
  -var="ops_agent_webhook_url=https://<your-aws-ops-agent-webhook>"
```

---

## 3. Cost & Free-Tier Guardrails

- **Local MCP execution:** `$0.00`.
- **Terraform default (`enable_ops_agent = false`):** `$0.00` (zero Ops Agent alarms or SNS resources created).
- **AWS Ops Agent Free Trial:** New AWS Ops Agent customers receive a **2-month free trial** (up to 10 agent spaces, 20 hrs/mo investigations, 15 hrs/mo evaluations, 20 hrs/mo chat).
- **Post-Trial Pricing:** `$0.0083` per active agent-second (`~$0.498/minute`), `$0.00` when idle. Alarms are configured with `evaluation_periods = 2` and `period = 300` (5-minute windows) to prevent transient single-request spikes from triggering paid investigations.
