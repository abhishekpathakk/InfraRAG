# About the InfraRAG Project

## What Is This Project, and Who Built It?
InfraRAG is a search tool for DevOps and cloud questions. You type an error, a symptom or a question, and it shows the matching parts of runbooks and official docs, with the source of each. It was built by Abhishek Pathak.

It covers Kubernetes, Docker, Istio, GitLab and AWS topics. A runbook is a page of steps for fixing a known problem.

## How Does This Project Work?
1. **Split:** the documents are cut into short passages.
2. **Search:** your question is matched by meaning and by keywords.
3. **Rank:** a small model on the server reads the best 10 passages with your question and scores each one.
4. **Answer or refuse:** if the best score is high enough, it quotes up to 5 passages with their sources. If not, it says that it found no answer.

## Does This Project Use an LLM or ChatGPT?
No. The live site does not use ChatGPT or another large language model to write answers. It quotes passages word for word. Two small open models run inside the app: BGE-small finds passages by meaning, and a MiniLM cross-encoder ranks them.

The code can also use Amazon Bedrock to write answers from the passages. That is switched off, which keeps the cost low.

## How Does This Project Avoid Hallucination?
Three things stop the AI from hallucinating (making things up) here:
- **It only quotes.** The live site does not write new sentences, so it cannot invent a command.
- **It shows the source** of every passage.
- **It refuses** when no passage matches well enough, or when the question names a product that the passages do not mention.

It can still pick the wrong passage, so read the passage before you act on it.

## What Tech Stack and AWS Services Does This Project Use?
| Part | Technology |
| --- | --- |
| Language | Python 3.12 |
| Search | BGE-small embeddings, BM25 keywords, Reciprocal Rank Fusion, MiniLM reranker |
| Web page | HTML and JavaScript on AWS Amplify |
| Search service | AWS Lambda container behind Amazon API Gateway |
| Visitor limit | Amazon DynamoDB |
| Images | Amazon ECR |
| Infrastructure as code | Terraform |
| Tests and builds | GitHub Actions |

## How Much Does This Project Cost to Run?
It is built to stay in or near the AWS free tier. Lambda and API Gateway charge only when someone asks a question, no server runs all day, and no paid AI model is used. Each visitor can ask 5 questions in 24 hours, which protects the bill.

## How Is the Quality of This Project Measured?
A benchmark asks questions with known answers, and also questions that the documents cannot answer. It counts how often the right passage is shown, how often a wrong one is shown, and how often the tool correctly refuses. An automatic check runs on every change and stops it if the results fall below set limits. The current numbers, including missed targets, are in the README on GitHub.

## What Are the Limitations of This Project?
- **It finds passages, it does not think.** It cannot combine facts or judge your system.
- **A match is about the topic.** The passage may still not answer your exact question.
- **It knows only its documents.** Other topics are refused.
- **The first question after a quiet time is slow,** about 20 seconds, because the search models have to load.
