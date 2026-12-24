# RAG benchmark

What a good RAG pipeline must do, how this project measures it, and what counts as passing.
Run it with:

```bash
python evaluation/benchmark.py --split dev     # tune against this
python evaluation/benchmark.py --split blind   # final check only, never tune against it
```

## Where the criteria come from

| Source | What it contributes |
|---|---|
| [BEIR](https://arxiv.org/abs/2104.08663) (retrieval benchmark, 18 datasets) | nDCG@10 as the main retrieval metric. Finding: BM25 is a robust baseline, and rerankers score best on average at a high compute cost. |
| [CRAG](https://arxiv.org/abs/2406.04744) (Comprehensive RAG Benchmark) | Grading: a wrong answer scores -1, "I don't know" scores 0, a correct answer +1. The mean is called truthfulness. |
| [RGB](https://arxiv.org/abs/2309.01431) | Negative rejection: decline when no retrieved document holds the answer. The best model tested reached only 45% in English. |
| [Ragas](https://arxiv.org/abs/2309.15217) | Definitions of faithfulness, answer relevance and context relevance. |
| [ML Test Score](https://research.google/pubs/pub46555/) (Google) | Production readiness counts automated, repeated tests, and the weakest section sets the score. |
| [OWASP LLM Top 10](https://genai.owasp.org/llmrisk/llm082025-vector-and-embedding-weaknesses/) | Treat retrieved text as untrusted, validate data sources, and control access. |

## How it is measured

- **Evidence, not filenames.** Each answerable question has a verbatim evidence string from the
  corpus. A chunk counts as relevant only if it contains that string, so finding the right file but
  the wrong passage is a miss. This also makes different chunkers comparable.
- **Refusals are never hits.** Retrieval is reported separately from the end-to-end result.
- **Shipped configuration.** The benchmark builds the chain with the same function as the CLI,
  API and MCP server.
- **Every rate has a 95% Wilson interval.** These sets are small, so read the interval too.

Two adaptations differ from CRAG. An answer is graded correct when a chunk it cites contains the
evidence, because offline mode quotes passages instead of writing prose. For unanswerable
questions, refusing scores +1 and answering scores -1. Scores are therefore not comparable with
published CRAG leaderboards.

## Targets

These are this project's own targets. The sources above define the metrics, not the pass marks.

| Area | Metric | Target |
|---|---|---|
| Retrieval | Recall@5 | at least 85% |
| Retrieval | nDCG@10 | at least 0.75 |
| Answers | Correct, end to end | at least 75% |
| Answers | Precision when answering | at least 90% |
| Refusal | Negative rejection | at least 90% |
| Overall | Truthfulness | at least 0.70 |
| Speed | p95 latency on a laptop | under 1 second |

## Data splits

| Split | Questions | Use |
|---|---|---|
| `bench_dev.json` | 25 answerable, 18 unanswerable | Tuning, together with the older golden, v1, v2 and v3 suites, which had already been seen. |
| `bench_test.json` | 37 answerable, 26 unanswerable | Written by the author of the pipeline changes, before those changes. |
| `bench_blind.json` | 80 answerable, 40 unanswerable | Written separately from `data/` alone, without seeing the pipeline or its results. Headline results come from here. |

## Known limits

- All three splits were written by an AI model, not by on-call engineers. Real incident questions
  would be a stronger test.
- An answer citing a different passage that is also right is graded wrong, so correctness is
  slightly understated.
- No language model writes the answers in offline mode, so this does not measure hallucination.
  Doing that needs a live model and claim-level checking.
