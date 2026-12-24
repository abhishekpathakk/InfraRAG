# Spec Delta

## Purpose

Exposes InfraRAG's grounded runbook retrieval as a Model Context Protocol (MCP) server so AWS Ops Agent and compatible MCP clients can query operational runbooks with verifiable citations and zero-cost local execution.

## ADDED Requirements

### Requirement: Runbook search MCP tool contract
The system SHALL expose an MCP tool named `search_runbooks` that accepts a required `question` string (non-empty, max 1000 characters) and an optional `type_filter` (`"internal"` or `"public"`), returning a structured JSON payload containing `answer`, `confidence`, `citations` (with corpus-relative `path` values), and `metrics`.

#### Scenario: Successful grounded runbook lookup
- **WHEN** an MCP client invokes `search_runbooks` with `question="How do I troubleshoot CrashLoopBackOff with Exit Code 137?"`
- **THEN** the server returns a grounded `answer`, `confidence` level, and non-empty `citations` list where every citation `path` is corpus-relative (starting with `data/`, never an absolute host path)

#### Scenario: Filtered lookup by corpus type
- **WHEN** an MCP client invokes `search_runbooks` with `type_filter="internal"`
- **THEN** only `"internal"` runbook chunks are eligible for retrieval and citation

#### Scenario: Invalid input validation
- **WHEN** an MCP client invokes `search_runbooks` with an empty `question`, a `question` exceeding 1000 characters, or an invalid `type_filter`
- **THEN** the server rejects the request with a clear validation error without executing retrieval

### Requirement: Deterministic refusal on out-of-domain queries
The system SHALL enforce the same relevance threshold and refusal invariant (`"I don't know based on the provided runbooks."`) as the HTTP `/ask` contract when no retrieved chunk meets `MIN_RELEVANCE_THRESHOLD`.

#### Scenario: Out-of-domain query returns deterministic refusal
- **WHEN** an MCP client invokes `search_runbooks` with `"How do I bake a chocolate cake?"`
- **THEN** the server returns the deterministic refusal string and an empty `citations` list

### Requirement: Dual-backend execution with zero-cost local default
The MCP server SHALL support both local in-process execution (`RAGChain` with local ONNX embeddings and `USE_MOCK_BEDROCK=true` at `$0.00` cost) and remote HTTP forwarding to the deployed `/ask` endpoint when `INFRARAG_API_URL` is configured.

#### Scenario: Local zero-cost execution without AWS credentials
- **WHEN** `INFRARAG_API_URL` is unset
- **THEN** the MCP server initializes `RAGChain` from local `index_cache` and answers `search_runbooks` calls with zero AWS API calls
