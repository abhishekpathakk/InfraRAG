# RAG benchmark

What a good RAG pipeline must do, how this project measures it, and what counts as passing.
Run it with:

```bash
python evaluation/benchmark.py --split dev            # tune against this
python evaluation/benchmark.py --split test --check   # the CI gate

# Once only, after the set is frozen with a git tag. Never tune against it.
python evaluation/benchmark.py --split blind_v3 --output evaluation/benchmark_report.json
python scripts/sync_readme_metrics.py                 # rebuilds the tables here and in the README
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
  the wrong passage is a miss. This also makes different chunkers comparable. Line breaks do not count, and the
  HTML code tags in one older label are read as backticks, because the pages no longer contain HTML.
- **What the reader sees comes first.** "Evidence visible on the first screen" (`evidence_on_first_page`)
  requires the evidence in the passages of the first page. Both screens fold passages of other pages under
  "More passages", and `evidence_in_answer` counts those too. "Correct" only requires that a cited
  passage contains the evidence. Runs before 25 December 2026 did not measure the first screen.
- **Refusals are never hits.** Retrieval is reported separately from the end-to-end result.
- **Shipped configuration.** The benchmark builds the chain with the same function as the CLI,
  API and MCP server.
- **Confidence bands.** Results are also split by the confidence label on each response, to check that
  a higher label really means a better answer. These rates cover every answered question, including
  unanswerable ones that should have been refused.
- **Related passages.** A refusal may offer nearby passages. The benchmark reports how often they held
  the evidence for a question that was wrongly refused. This never counts as a correct answer.
- **Every rate has a 95% Wilson interval.** These sets are small, so read the interval too.

Two adaptations differ from CRAG. An answer is graded correct when a chunk it cites contains the
evidence, because offline mode quotes passages instead of writing prose. For unanswerable
questions, refusing scores +1 and answering scores -1. Scores are therefore not comparable with
published CRAG leaderboards.

## Targets and results

The targets are this project's own. The sources above define the metrics, not the pass marks. The
75% target for correct answers was set for the lenient measure, and the stricter user-visible measure
is held to it too. `scripts/sync_readme_metrics.py` writes this section from the benchmark reports.

<!-- results:start -->
### `bench_blind_v3.json`

| Area | Metric | Target | Result | 95% interval | Verdict |
|---|---|---|---|---|---|
| Answers | **Evidence visible on the first screen** | at least 75% | 71.0% (88/124) | 62.4% to 78.2% | **missed** |
| Answers | Evidence anywhere in the answer, folded passages included | at least 75% | 78.2% (97/124) | 70.2% to 84.6% | met |
| Answers | Cites a passage holding the evidence ("correct") | at least 75% | 78.2% (97/124) | 70.2% to 84.6% | met |
| Answers | Precision when answering | at least 90% | 87.4% (97/111) | 79.9% to 92.3% | **missed** |
| Refusal | Negative rejection | at least 90% | 86.7% (39/45) | 73.8% to 93.7% | **missed** |
| Overall | Truthfulness | at least 0.70 | 0.686 | - | **missed** |
| Retrieval | Recall@5 | at least 85% | 87.9% (109/124) | 81.0% to 92.5% | met |
| Retrieval | nDCG@10 | at least 0.75 | 0.779 | - | met |
| Speed | p95 latency on a laptop | under 1000 ms | 341 ms | - | met |

| Confidence | Questions | Answered | First screen shows the evidence | Cites the right passage |
|---|---|---|---|---|
| high | 0 | 0 | 0/0 | 0/0 |
| medium | 117 | 117 | 88/117 | 97/117 |
| low | 52 | 0 | 0/0 | 0/0 |

Wrongly refused questions whose evidence was among the related passages: 7/13. Rightly refused questions that still showed related passages: 25/39.

### `bench_blind.json`

| Area | Metric | Target | Result | 95% interval | Verdict |
|---|---|---|---|---|---|
| Answers | Evidence anywhere in the answer, folded passages included | at least 75% | 62.5% (50/80) | 51.5% to 72.3% | **missed** |
| Answers | Cites a passage holding the evidence ("correct") | at least 75% | 63.8% (51/80) | 52.8% to 73.4% | **missed** |
| Answers | Precision when answering | at least 90% | 83.6% (51/61) | 72.4% to 90.8% | **missed** |
| Refusal | Negative rejection | at least 90% | 90.0% (36/40) | 76.9% to 96.0% | met |
| Overall | Truthfulness | at least 0.70 | 0.608 | - | **missed** |
| Retrieval | Recall@5 | at least 85% | 91.2% (73/80) | 83.0% to 95.7% | met |
| Retrieval | nDCG@10 | at least 0.75 | 0.819 | - | met |
| Speed | p95 latency on a laptop | under 1000 ms | 615 ms | - | met |

This run did not record confidence bands or related passages.
<!-- results:end -->

## Question sets

Active sets:

| Set | Questions | Use |
|---|---|---|
| `bench_dev.json` | 25 answerable, 18 unanswerable | Tuning. |
| `bench_test.json` | 37 answerable, 26 unanswerable | The CI gate. Written by the author of the pipeline changes, before those changes. |
| `bench_blind_v4.json` | 96 answerable, 34 unanswerable | **Spent.** Written with the Kubernetes pages in view. First run: `evaluation/benchmark_report_blind_v4.json`. |
| `bench_blind_v3.json` | 124 answerable, 45 unanswerable | **Spent.** The headline result. Its author saw only `data/`. It later helped choose the number of passages shown, so its latest result is not a blind one. |
| `bench_blind_v2.json` | 80 answerable, 40 unanswerable | **Spent**, now practice data. Its questions lean towards fixes. Results: `evaluation/benchmark_report_blind_v2.json`. |

Historic sets. They stay in the repository, hash-locked where listed in `frozen_dataset_hashes.json`,
so that old results can be checked. Do not report new gains from them:

| Set | Status |
|---|---|
| `bench_blind.json` | **Spent.** It was run once and its results are published, so it can no longer show how the pipeline does on unseen questions. Its freeze tag was cut after that run, not before. |
| `dev_calibration_dataset.json` | Older tuning questions, already seen. Not hash-locked. |
| `held_out_dataset_v2.json`, `held_out_dataset_v3.json`, `held_out_dataset_v4.json` | Older suites, already seen. Only `scripts/evaluate_deployed_parity.py` still reads them, to test the deployed endpoint. |
| `golden_dataset.json`, `held_out_dataset.json` | Older suites, already seen. Only the hash check still reads them. |

## Known limits

- Some unanswerable questions in the first blind set are plainly off-topic, which makes them easy to
  refuse, so its negative rejection is flattering. In `bench_blind_v2.json`, 34 of the 40 are about
  related tools or settings that the runbooks do not cover, and 6 are off-topic.
- The absence of an answer was checked by keyword search and by reading the matches. Each
  unanswerable question in `bench_blind_v2.json` records its search terms and how many files matched.
- All splits were written by an AI model, not by on-call engineers. Real incident questions
  would be a stronger test.
- An answer citing a different passage that is also right is graded wrong, so correctness is
  slightly understated.
- No language model writes the answers in offline mode, so this does not measure hallucination.
- The tables use the built-in choice of passages. With Gemini choosing from 25 passages (the live site), blind_v4 gave 92 of
  96 on the first screen and 34 of 34 refused, against 70 and 24 (now 26). This was measured on 25 Dec 2026 outside `benchmark.py`, on a
  seen set, see `evaluation/gemini_report.json`. CI does not repeat it, because it needs a key and the network.
- On 72 new questions the live site got 31 of 45 fully right and refused 25 of 27, see
  `evaluation/blind_review_2026-12-26.json`. The sets here did not predict that. A score check refused 8 of the 45 before
  Gemini saw them, while the same check looked perfect here: of the 78 seen questions it blocked, 76 were rightly refused.
  Questions in the words of someone on call score far lower than questions written from the documents.

- Most unanswerable questions in `bench_blind_v3.json` name a product the runbooks barely mention, which
  makes them easier to refuse than a missing setting would be.

## Which passages are shown

`src/passages.py` chooses them. The weights were chosen on the 442 answerable questions of all six sets, all
seen before. Each step was measured on those questions:

| Step | Evidence on the first screen |
|---|---|
| Before: up to 5 passages share 2,000 characters | 276 |
| Quote passages whole | 284 |
| Choose the first page by all its good passages and its place in the first search | 295 |
| Add the next two sections of the first page when they are related | 300 |

Answers that cite only other passages fell from 56 to 51. Refusals did not change. The first screen got longer:
its median went from about 1,500 to about 2,300 characters. Reranking 20 candidates instead of 10 was tried and rejected.

## Refusal and confidence rules

These rules apply when Gemini is off or fails. Otherwise Gemini picks up to 3 of the first 25 passages or refuses, and the product rule still applies.

Both cutoffs apply to the reranker score of the best passage and were chosen on questions already seen.

- Below 0.7 the pipeline refuses, and lists up to 3 passages scoring at least 0.05 as related reading.
- A question with a word that no runbook uses must score at least 0.95 to be answered.
- An answer is refused when the question names a product (`src/products.py`) that no quoted passage names.
- "High" confidence is never given on a score. It needs Gemini to judge the passages a complete answer without a conflict. Other answers are "medium".

Until 25 Dec 2026 "high" meant a score of at least 0.95, and the tables above still use that. On the dev set it was right 21 times in 22. On the later blind sets it was right 33 times in 47 and 61 times in 77 (72 in 86 with the current settings and pages), so
it was dropped. On all 645 seen questions, 74% of the "high" answers showed the evidence, against 70% of the "medium" ones.

## Second search after a refusal (27 December 2026)

When Gemini picks nothing, it is asked for two search queries in the words of the documentation. Both are searched, the two
lists are merged by rank, and Gemini chooses once more from the best 25, for the visitor's own question. The same rule as
before decides if the answer is shown. There is no second search for off-topic questions, single words, questions about this
project, or when Gemini is off.

| Prototype run, questions seen before | Result |
|---|---|
| Hard questions with an answer in the documents | 32: 20 answered at first, 12 refused |
| Those 12 after the second search | 10 got passages that fit, one of them only in part. 2 stayed refused |
| Questions without an answer | 45: 3 answered at first, 6 not sent to Gemini, 36 refused |
| Those 36 after the second search | 36 stayed refused |

- **Not a blind result.** The answerable questions were picked because the search had trouble with them, and the author of the
  change read the passages. The rows are in `evaluation/second_search_2026-12-27.json`.
- After it was built, 5 of the 10 and 6 new questions without an answer were asked again: 5 answered, 6 refused.
- The benchmark tables above do not change, because they are measured without Gemini.
- **Tried and dropped:** merging more than the best 50 of each search. The evidence was among the 25 passages for 412 to 415
  of 442 questions at every depth from 75 to 1,000, against 413 now.

### The product check comes before the second search (27 December 2026)

A question that names a product is only answered from a passage that names it too. "Postgres WAL receiver won't start after a
weekend off" was refused, because the passage about Patroni and `pg_stat_wal_receiver` never says "Postgres". Such passages now
count as Postgres. A passage that fails the check now leads to the second search, and before it led straight to a refusal.

- With Gemini, 15 questions that name a product, 14 of them seen before: that one is now answered as a possible match, 3 with
  an answer stayed answered, and 11 without one stayed refused.
- The built-in choice gives the same counts on all six sets.
- **Tried and dropped:** one more Gemini request that checks if a "possible" answer is about the same component. It kept all 18
  good answers, but stopped only 1 of the 4 wrong ones that visitors or reviewers had seen.

### GitLab pages refreshed (27 December 2026)

63 pages were added and 90 changed. 17 pages that GitLab removed were kept, because locked questions refer to some of them. No question set changed.

| All six sets, seen before, without Gemini | Before | After |
|---|---|---|
| Right, of 442 | 325 | 328 |
| Answered from other passages only | 53 | 50 |
| Refused by mistake, of 442 | 64 | 64 |
| Rightly refused, of 203 | 168 | 168 |

- `bench-blind-v2-006` can no longer be answered as written, because GitLab replaced the sentence it is about. It counts as a miss.
- `blind-013` was refused before and is now answered from the wrong page. With Gemini it gets the right one.
