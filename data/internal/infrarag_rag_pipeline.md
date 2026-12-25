# RAG Runbook: How the InfraRAG Pipeline Works and How to Fix It

## What Is RAG (Retrieval-Augmented Generation)?
RAG is a way to answer questions from your own documents. It has three steps:
1. **Retrieve:** search the documents for the passages that best match the question.
2. **Augment:** give those passages to the answer step, so it works from them and not from memory.
3. **Generate:** write the answer and cite the passages it came from.

RAG suits questions whose answers must come from your own documents and show their source. Adding a document needs a new index, not a newly trained model.

InfraRAG quotes the passages it finds and does not write new text. Every quote comes from a runbook, but it can still pick the wrong passage.

## How the RAG Pipeline Answers a Question
1. **Chunking:** each Markdown file is split at its headings into passages of up to 400 tokens.
2. **Embedding:** the BGE-small model turns each passage into a vector, a list of numbers that stands for its meaning.
3. **Search:** the question is matched by meaning (vectors) and by keywords (BM25). Reciprocal Rank Fusion merges both lists and keeps the best 25 passages.
4. **Reranking:** the reranker, a cross-encoder model, reads the question with each of the first 10 passages and scores the match from 0 to 1.
5. **Choose or refuse:** on the live site, Google Gemini reads the best 25 passages and picks up to 3 that answer the question, or none. Without Gemini, the scores decide: if the best one is at least 0.7, it quotes up to 5 passages and marks the answer "Not checked". Otherwise it says "I don't know".
6. **Quote:** the chosen passages are shown word for word with their sources.

There is no vector database. The index is a set of files in `index_cache/`, searched in memory.

## Why the RAG Says "Not Enough Evidence"
No passage answered the question well enough. The usual causes are:
- **Not covered:** no runbook covers the topic. Add one and rebuild the index.
- **Unknown word:** the question uses a word that is in no runbook, often a product name. Without Gemini, the best score must then be at least 0.95.
- **Another product:** the question names a product, such as Nomad, that no quoted passage mentions.
- **Too short:** one word, such as `k8s`, says little about what you need. Ask a full question.
- **Old index:** a runbook was added or changed, but the index was not rebuilt.

Look at the "Closest runbooks" list under the refusal, because the right passage is sometimes there.

## The RAG Gives a Wrong or Incomplete Answer
"Possible document match" and "Not checked" mean that a passage may only fit the topic. "Strong document match" means that Gemini judged it a complete answer, and Gemini can be wrong. Read the cited passage, then check:
1. **Wrong runbook:** ask again with the exact error text or the name of the tool.
2. **Right runbook, but the fix is missing:** open the file and read the sections after the cited one.
3. **Runbook out of date:** correct it and rebuild the index.

To see the cited passages and their scores for a question:
```bash
python cli.py ask "How do I drain a Kubernetes node?"
```

## Add a Runbook to the RAG and Rebuild the Index
1. Write one Markdown file per problem in `data/internal/`. Name the product in each heading, because sections are searched separately.
2. Rebuild the index. This can take 20 minutes or more on a laptop:
```bash
python cli.py ingest
```
3. Restart the app, because it keeps the old index in memory. In the Streamlit app, the **Re-index Runbooks** button rebuilds and reloads the index.
4. Ask a question that the new runbook should answer.

## Check RAG Quality After a Change
```bash
python evaluation/benchmark.py --split test --check
```
This asks a fixed set of questions with known answers, and fails if the results drop below set limits. The main measures are:
- **Recall@5:** how often the right passage is among the first 5 results.
- **Negative rejection:** how often it says "I don't know" when no runbook covers the question.
- **Truthfulness:** right results minus wrong answers, divided by all questions.

Passing does not prove that new questions work, so ask a few of your own too.
