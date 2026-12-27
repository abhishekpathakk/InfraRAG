# InfraRAG Document Corpus & Attribution Sources

Where the runbooks in `data/` come from, and their licences.

- The public licences below are as stated upstream on 24 December 2026. Copies of the texts are in [licenses/](licenses/).
- The Kubernetes and Istio pages come from the commits named below. The GitLab pages were refreshed on
  27 December 2026 from the commit named below, except 17 older pages listed there.
- Changes made to the GitLab copies: `scripts/fetch_sources.sh` keeps only Markdown files, replaces the sample Slack
  webhook host and converts HTML inside the Markdown to Markdown (18 pages, `scripts/plain_html.py`). Other edits, if
  any, were not recorded.
- The internal runbooks are licensed under [Apache 2.0](LICENSE).

---

## Corpus Overview

| Source Identifier | Type | Origin Repository | Extracted Path | Ingested Topics | License |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`internal`** | `internal` | Local Repository | `data/internal/` | Kubernetes OOMKilled, CrashLoopBackOff, NodeDiskPressure, Ingress 504, Istio 503, STRICT mTLS, Docker Space, AWS NLB, AWS RDS, InfraRAG itself, and basics of cloud, AWS, DevOps and GitLab CI/CD | Apache 2.0 |
| **`kubernetes`** | `public` | [kubernetes/website](https://github.com/kubernetes/website) | `data/public/kubernetes/` | The Tasks and Concepts sections | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| **`istio`** | `public` | [istio/istio.io](https://github.com/istio/istio.io) | `data/public/istio/` | Envoy Proxy Diagnostics, Service Mesh Connectivity, Ingress/Egress Troubleshooting, Traffic Management | [Apache 2.0](https://github.com/istio/istio.io/blob/master/LICENSE) |
| **`gitlab`** | `public` | [gitlab-com/runbooks](https://gitlab.com/gitlab-com/runbooks) | `data/public/gitlab/` | Production SRE Incident Runbooks, Patroni/Postgres Failover, Gitaly Storage, Sidekiq Queue Saturation | [MIT License](https://gitlab.com/gitlab-com/runbooks/-/blob/master/LICENSE) |

---

## Detailed Source Registries

### 1. Internal Incident Runbooks (`type=internal`)
- **Directory:** `data/internal/`
- **Description:** Sample runbooks written for this project.
- **Coverage:**
  - `kubernetes_oom_killed.md` (Exit Code 137, Cgroups, JVM flags)
  - `kubernetes_crashloopbackoff.md` (Exit Codes 1, 139, 143, Probe failures)
  - `kubernetes_node_disk_pressure.md` (Kubelet evictions, ephemeral storage, image pruning)
  - `kubernetes_ingress_504_gateway_timeout.md` (Nginx Ingress / ALB timeouts, connection draining)
  - `istio_503_service_unavailable.md` (Envoy UF/UC response flags, proxy synchronization)
  - `istio_mtls_strict_failures.md` (PeerAuthentication STRICT vs DestinationRule ISTIO_MUTUAL)
  - `docker_daemon_out_of_space.md` (Docker overlay2 block/inode exhaustion, daemon.json rotation)
  - `aws_network_load_balancer_unhealthy_hosts.md` (Target.FailedHealthChecks, Security Group mismatches)
  - `aws_rds_storage_and_snapshots.md` (increasing storage, autoscaling, snapshots, restores)
  - `infrarag_rag_pipeline.md` (what RAG is, how this pipeline works, refusals, rebuilding the index)

---

### 2. Kubernetes Documentation (`type=public`, `source=kubernetes`)
- **Repository URL:** [https://github.com/kubernetes/website](https://github.com/kubernetes/website)
- **Upstream Documentation:** [https://kubernetes.io/docs/](https://kubernetes.io/docs/)
- **License:** Creative Commons Attribution 4.0 International ([CC BY 4.0](https://github.com/kubernetes/website/blob/main/LICENSE))
- **Ingestion Scope:**
  - `content/en/docs/tasks/` and `content/en/docs/concepts/`, 381 pages from commit `1c12e12808b6b92492bdbd90be226ffb8407e1cb`
  - Changed: Hugo markup converted to plain Markdown, example files inlined, "What's next" lists removed (`scripts/fetch_kubernetes_docs.py`)

---

### 3. Istio Service Mesh Documentation (`type=public`, `source=istio`)
- **Repository URL:** [https://github.com/istio/istio.io](https://github.com/istio/istio.io)
- **Upstream Documentation:** [https://istio.io/latest/docs/](https://istio.io/latest/docs/)
- **License:** [Apache 2.0](https://github.com/istio/istio.io/blob/master/LICENSE)
- **Ingestion Scope:**
  - `content/en/docs/ops/`, 57 pages from commit `bb21194dc67459ce629fec5b65c565737215a0c3` (the released 1.32 documentation)
  - Changed: Hugo markup converted to plain Markdown, with the versions and addresses that the website fills in. Pages without text left out (`scripts/fetch_istio_docs.py`)

---

### 4. GitLab Production Runbooks (`type=public`, `source=gitlab`)
- **Repository URL:** [https://gitlab.com/gitlab-com/runbooks](https://gitlab.com/gitlab-com/runbooks)
- **Upstream Documentation:** [https://gitlab.com/gitlab-com/runbooks](https://gitlab.com/gitlab-com/runbooks)
- **License:** [MIT License](https://gitlab.com/gitlab-com/runbooks/-/blob/master/LICENSE)
- **Ingestion Scope:**
  - `docs/` (High-availability database failovers, background worker queue saturation, network partition mitigations)
  - 717 pages from commit `4fec93ac89a4ccb819058d9ead88f1b24cf9183d` (24 December 2026). When folders share a file name, one page is kept
  - 17 pages that GitLab has since removed are kept from the earlier copy, whose commit was not recorded, because the locked
    question sets refer to some of them: six `Orbit*.md` alerts, `asset-proxy-down.md`, `gkg-dispatcher.md`, `gkg-indexer-code.md`,
    `gkg-indexer-sdlc.md`, `haproxy-backend-no-active-servers.md`, `manual-deployment.md`, `nats-jetstream.md`, `nats-server.md`,
    `orbit-query.md`, `sdlc-freshness.md` and `ssh-maxstartups-breach.md`

---

## Metadata Model Schema
Every chunk extracted across these sources is assigned structured metadata:
```json
{
  "chunk_id": "public/gitlab/DuoWorkflowSvcServiceLlmErrorSLOViolation.md-c4",
  "source_file": "DuoWorkflowSvcServiceLlmErrorSLOViolation.md",
  "section_title": "Severities",
  "source": "gitlab",
  "path": "data/public/gitlab/DuoWorkflowSvcServiceLlmErrorSLOViolation.md",
  "type": "public",
  "token_count": 118
}
```
Query-time filtering (`type=internal` or `type=public`) is available in the CLI, API, MCP server and web page.
