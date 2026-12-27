# InfraRAG: cited answers from DevOps runbooks

[![CI Pipeline](https://github.com/abhishekpathakk/InfraRAG/actions/workflows/ci.yml/badge.svg)](https://github.com/abhishekpathakk/InfraRAG/actions)
[![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)](https://www.python.org/downloads/release/python-3120/)
[![Neural Embeddings](https://img.shields.io/badge/Embeddings-BGE--Small--v1.5%20(ONNX)-green.svg)](https://huggingface.co/BAAI/bge-small-en-v1.5)
[![AWS Bedrock](https://img.shields.io/badge/AWS-Amazon%20Bedrock%20(Optional)-orange.svg)](https://aws.amazon.com/bedrock/)
[![Terraform](https://img.shields.io/badge/IaC-Terraform-purple.svg)](https://www.terraform.io/)

InfraRAG is a search tool for DevOps teams, built with retrieval-augmented generation (RAG). You ask about an error, a
symptom or a how-to. It shows the exact part of the runbook that answers, with its source. If the answer is not in the
documents, it says so.

### Why I built it

When a server goes down, engineers search through hundreds of pages of documents. A general chatbot is faster, but it may
make up a command, and in production that is dangerous. So here the AI does not write the answer. It only picks the right
passages, and the text comes word for word from the documents.

**What I learned:** in infrastructure, a wrong answer is worse than no answer.

### How it works

1. **Split:** 1,187 runbooks and pages (Kubernetes, Istio, GitLab and internal guides) become about 13,500 passages. A code
   block is split only when it is longer than a passage.
2. **Search:** BGE-small embeddings find passages by meaning, and BM25 finds exact words such as error codes. Reciprocal
   Rank Fusion merges both lists.
3. **Rank:** a MiniLM cross-encoder scores the best 10 against the question.
4. **Pick or refuse:** on the live site, Google Gemini reads the first 25 and picks up to 3 that answer the question, or
   none. It also says if they are incomplete or disagree.
5. **Quote:** the picked passages are shown as written, with their sources.

It runs locally at no cost, and serverless on AWS Lambda. By default no large language model is involved and nothing
leaves your machine: the cross-encoder then decides whether to answer. Amazon Bedrock can also write the answers, but that
path has not been tested live.

### Results

169 questions (124 answerable, 45 not), scored end to end at the default settings. **They are no longer
unseen:** they helped choose the current settings, so real use can be weaker.

<!-- results:start -->
| Metric | Earlier pipeline | Current pipeline |
|---|---|---|
| **Evidence visible on the first screen** | not measured | 88/124 |
| Evidence anywhere in the answer, folded passages included | 52/124 | 97/124 |
| Answer cites a passage holding the evidence | 85/124 | 97/124 |
| Answered, but cited only other passages | 28/124 | 14/124 |
| Refused a question it could have answered | 11/124 | 13/124 |
| Correctly refused unanswerable questions | 23/45 | 39/45 |
| Right passage in the top 5 | 106/124 | 109/124 |
| Truthfulness (-1 to +1) | 0.343 | 0.686 |
| Median latency on a laptop | 10 ms | 240 ms |
<!-- results:end -->

The first run on the newest blind set, before the latest changes, was weaker: 57 of 96 answers showed the evidence, 13 cited only the wrong passages, and 25 of 34 unanswerable
questions were refused. That set has been seen since then too.

**Known weaknesses:** it misses its targets for the first screen, precision, refusals and truthfulness. Without Gemini, answers are
marked "Not checked", so read the passage before acting. It often answers a
question about a missing detail, such as a default value, from a page on the same topic. The questions were
written by an AI model that saw only the corpus. Method, targets and limits:
[docs/RAG_BENCHMARK.md](docs/RAG_BENCHMARK.md).

### With Gemini choosing the passages

On the live site, `gemini-3.5-flash-lite` gets the question and the first 25 passages of the search. It returns the
numbers of up to 3 that answer it, or none, and says if they are complete and if they disagree. If it picks none,
it suggests other search words, and the search runs once more. It writes no part of the answer. The
results of 25 December 2026 on the 130 questions of the newest set, which had been seen before (the built-in choice now
refuses 26 of 34):

| Metric | Built-in choice | Gemini chooses |
|---|---|---|
| Evidence visible on the first screen | 70/96 | 92/96 |
| Refused a question it could have answered | 18/96 | 1/96 |
| Correctly refused unanswerable questions | 24/34 | 34/34 |
| "Strong document match" was right | not given | 86/86 |

Every row is in [evaluation/gemini_report.json](evaluation/gemini_report.json).

**New questions score lower.** An AI reviewer that had not worked on the code wrote 72 questions, which were locked,
asked once on the live site on 26 December 2026 and graded by the same reviewer:

| 72 unseen questions | Result |
|---|---|
| The documents have the answer (45) | 31 right, 3 partly right, 1 wrong, 10 refused by mistake |
| The documents do not have it (27) | 25 refused, 2 answered with a wrong page |
| "Strong document match" (23) | 22 right, 1 partly right |

Every question and grade is in [evaluation/blind_review_2026-12-26.json](evaluation/blind_review_2026-12-26.json).
A score check had refused 8 of the 45 before Gemini saw them. After that was fixed, the affected questions were asked
again, which makes 35 or 36 of 45 right, because Gemini judges one of them differently from run to run, and 25 of 27
refused. That is not a blind result. **Wording still matters:** of 10
questions that were also asked in other words, 7 got a different grade.

**A second search after a refusal** was added on 27 December 2026 for such questions. For "stop k8s putting api creds in
every pod" it searches for `automountServiceAccountToken`. Of 12 refused questions that the documents do answer, 10 then got
passages that fit, and all 36 refused questions without an answer stayed refused. These questions had been seen before, and the 12
were picked because the search had trouble with them, so this is not a blind result:
[evaluation/second_search_2026-12-27.json](evaluation/second_search_2026-12-27.json).

If Gemini takes over 10 seconds, fails or reaches its free limit, a second Gemini model is asked. If that
fails too, the built-in choice answers and the page says "Not checked". The question is sent to Google, whose
[free-tier terms](https://ai.google.dev/gemini-api/terms) let it use the text to improve its products. To use it
yourself, put `PASSAGE_CHOOSER=gemini` and `GEMINI_API_KEY=...` in `.env`, which git ignores.

The live site is a web page on AWS Amplify that calls the search on AWS Lambda. Each visitor can ask 5 questions.

## Quick start

You need Python 3.12 or newer. No AWS account is needed.

```bash
git clone https://github.com/abhishekpathakk/InfraRAG.git
cd InfraRAG
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt

python cli.py ask "What causes container Exit Code 137?"
python cli.py ask "How do I troubleshoot Patroni failover?" --type public
python cli.py interactive
```

The index is included. The first question downloads two small models (about 160 MB). After changing
`data/`, rebuild the index with `python cli.py ingest`, which can take 20 minutes or more on a laptop.

```bash
pytest                                                # tests
ruff check . && mypy src                              # static checks
python evaluation/benchmark.py --split test --check   # the quality gate CI runs
```

Other ways to use it:

- **MCP server**, for AI agents: `python -m src.mcp_server`. See [docs/aws-ops-agent.md](docs/aws-ops-agent.md).
- **Web page**: `python -m http.server 8080 --directory ui`. It calls the live AWS endpoint, where
  visitors get 5 questions.
- **Streamlit app**: `pip install streamlit`, then `streamlit run ui/app.py`.
- **HTTP API**: described in [docs/openapi.yaml](docs/openapi.yaml).

## Architecture

```mermaid
flowchart LR
    subgraph Index
        D[1,187 Markdown files] --> C[Chunker<br/>whole blocks, max 400 tokens]
        C --> E[BGE-small vectors + BM25]
    end
    subgraph Query
        Q[Question] --> S[Vector and keyword search]
        E --> S
        S --> F[Reciprocal Rank Fusion<br/>top 10]
        F --> R[Cross-encoder reranker]
        F -->|top 25| L[Gemini picks up to 3 or none<br/>optional, on in the live site]
        L -->|none, first time| W[Gemini suggests other search words]
        W --> S
        L -->|none again| N[I don't know]
        L -->|up to 3| G[Quote passages<br/>or call Bedrock]
        L -.->|off or failing| R
        R -->|best score below 0.7| N
        R -->|top 5, marked Not checked| G
        G --> V[Answer with citations]
    end
```

A refusal can also list the closest runbooks, marked as possibly not answering the question.

The CLI, API, MCP server and benchmark all build this chain with `create_chain()` in
[src/chain.py](src/chain.py). An index records the model that built it, and loading it with a
different model fails.

## Design decisions

| Decision | Why |
|---|---|
| Exact in-memory search, no vector database | Searching about 13,500 vectors takes milliseconds. A managed vector store has a monthly cost even when idle. |
| Without Gemini, the cross-encoder decides when to refuse | Cosine scores do not separate the cases: nonsense text scored 0.64 and real questions started at 0.70. |
| Only Gemini can mark an answer as a strong match | A topic score is not a chance of being right. On 645 seen questions about a quarter of the answers missed the point at every cutoff we tried. |
| Chunks capped at 400 tokens | BGE-small ignores text after 512 tokens. |
| The first page is chosen by all its passages and its place in the first search | A reranker gives many passages on one topic nearly the same score. This put the right text on the first screen for 300 of 442 benchmark questions, up from 276. |
| Quoting instead of generating by default | It is free, and commands reach the reader exactly as written. The cost is longer, less direct answers. |
| Lambda in a container | It scales to zero, and the models and index ship inside the image. |

## Deploying to AWS

Read these first:

- On the live Lambda (1024 MB), a question takes about 2 to 10 seconds with Gemini on (median 3 to 4), and 11 to 21 seconds after a quiet
  period. These are 84 test questions and a few manual tests from 25 December 2026.
- Each visitor's IP address can ask 5 questions. A sixth blocks it for 24 hours. Addresses in
  `unlimited_ips` have no limit.
- Terraform also requires an API key by default. The web page does not send one, so set
  `require_api_key=false` to use the page.
- Terraform requires an image digest, which CI prints in its job summary.

```bash
cd terraform
terraform init
terraform plan -var="lambda_image_digest=sha256:<digest>" -out=tfplan
terraform apply tfplan
```

After deploying:

- **State is local.** Back up `terraform/terraform.tfstate`. It is git-ignored, contains the API key,
  and an apply without it tries to create everything again. [terraform/versions.tf](terraform/versions.tf)
  has an example S3 backend.
- **`infrarag-ingest` does not ingest.** It fails every request and changes nothing. To update the
  index, run `python scripts/build_local_index.py`, commit the result and deploy the new image.
- **Bedrock mode:** build the index with
  `python scripts/build_live_index.py --upload-s3 --bucket <s3_bucket_name output>`, then apply with
  `embedding_provider=bedrock`, `use_mock_bedrock=false` and `embedding_dimension=1024`. It is billed
  per token and has not been tested live.
- **Teardown:** `terraform destroy` stops if the bucket still holds files. To delete them too, first
  apply with `-var="force_destroy_bucket=true"`.

An idle deployment costs little: S3 and ECR storage are the only standing charges. Amazon Bedrock is
optional and billed per token. This project's account has a Bedrock quota of zero, so that path is
covered by code but not verified live.

## Data and licences

The code and the internal runbooks are licensed under [Apache 2.0](LICENSE). The public documents keep their own licences, listed in [NOTICE](NOTICE).

Sources are listed in [SOURCES.md](SOURCES.md). The Kubernetes and Istio pages come from recorded commits. The GitLab pages were refreshed on 27 December 2026 from a recorded commit.

1. **`internal`** ([data/internal/](data/internal/)): 15 pages written for this project: 11 runbooks (OOMKilled, CrashLoopBackOff, NodeDiskPressure, 504 Timeout, Istio 503 UF/UC, STRICT mTLS bypass, Docker out-of-space, AWS NLB unhealthy hosts, AWS RDS storage and snapshots, stuck Kubernetes namespaces and volumes, and this RAG pipeline), and 4 pages on cloud, DevOps and GitLab basics and on the project itself. Licensed under [Apache 2.0](LICENSE).
2. **`kubernetes`** ([data/public/kubernetes/](data/public/kubernetes/)): 381 pages (the Tasks and Concepts sections, converted to plain Markdown by `scripts/fetch_kubernetes_docs.py`) from [kubernetes/website](https://github.com/kubernetes/website). Licensed under [CC BY 4.0](licenses/kubernetes-website-CC-BY-4.0.txt).
3. **`istio`** ([data/public/istio/](data/public/istio/)): 57 pages (the Operations section, converted to plain Markdown by `scripts/fetch_istio_docs.py`) from [istio/istio.io](https://github.com/istio/istio.io). Licensed under [Apache 2.0](licenses/istio-io-Apache-2.0.txt).
4. **`gitlab`** ([data/public/gitlab/](data/public/gitlab/)): 734 Markdown production runbooks from [gitlab-com/runbooks](https://gitlab.com/gitlab-com/runbooks). Licensed under the [MIT License](licenses/gitlab-runbooks-MIT.txt).

The public licences are as stated upstream on 24 December 2026. Copies of the licence texts are in [licenses/](licenses/).

To fetch the current public sources, then rebuild the index:

```bash
./scripts/fetch_sources.sh
python cli.py ingest
```

Development notes are in [learn.md](learn.md).
