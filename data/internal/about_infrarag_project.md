# About the InfraRAG Project

## What Is This Project, and Who Built It?
InfraRAG is a search tool for DevOps and cloud questions. You type an error, a symptom or a question, and it shows the matching parts of runbooks and official docs, with the source of each. It was built by Abhishek Pathak. The code is on GitHub: https://github.com/abhishekpathakk/InfraRAG

It covers Kubernetes, Docker, Istio, GitLab and AWS topics. A runbook is a page of steps for fixing a known problem.

## What Can I Ask InfraRAG? What Questions Can It Answer?
Ask about an error, a symptom, a how-to or a basic term. For example:
- **Kubernetes:** "How do I roll back a deployment?"
- **AWS:** "What is the difference between a security group and a network ACL?"
- **GitLab:** "What is a GitLab runner?"
- **Docker:** "Docker host has no space left on device"
- **Basics:** "What is infrastructure as code?"
- **This project:** "How does this project avoid hallucination?"

## Architecture of This Project: How Does It Work?
1. **Split:** the documents are cut into short passages.
2. **Search:** your question is matched by meaning and by keywords.
3. **Rank:** a small model on the server reads the best 10 passages with your question and scores each one.
4. **Choose or refuse:** Google Gemini reads the best 25 passages and picks up to 3 that answer the question, or none. It also says if they are a complete answer and if they disagree. If Gemini is slow or unavailable, a second Gemini model is asked. If that fails too, the scores decide, and the page says that the answer was not checked.
5. **Quote:** it shows the chosen passages word for word with their sources. If there are none, it says that it found no answer.

## Does This Project Use AI, an LLM or ChatGPT?
Yes, but not to write answers, and not ChatGPT. Two small open models run inside the app: BGE-small finds passages by meaning, and a MiniLM cross-encoder ranks them. Then a large language model, Google Gemini Flash-Lite, picks the passages that answer the question, or refuses. It replies only with passage numbers, and the site quotes those passages word for word.

Questions may be sent to Google for this. On the free tier Google can use them to improve its products, so do not type passwords or private details.

## How Does This Project Avoid Hallucination?
Three things stop the AI from hallucinating (making things up) here:
- **It only quotes.** Gemini chooses passages by number and writes nothing that you read, so it cannot invent a command.
- **It shows the source** of every passage.
- **It refuses** when no passage answers the question, or when the question names a product that the passages do not mention.

It can still pick the wrong passage, so read the passage before you act on it.

## What Tech Stack and AWS Services Does This Project Use?
| Part | Technology |
| --- | --- |
| Language | Python 3.12 |
| Search | BGE-small embeddings, BM25 keywords, Reciprocal Rank Fusion, MiniLM reranker |
| Choice of passages | Google Gemini Flash-Lite, free tier |
| Web page | HTML and JavaScript on AWS Amplify |
| Search service | AWS Lambda container behind Amazon API Gateway |
| Visitor limit | Amazon DynamoDB |
| Images | Amazon ECR |
| Infrastructure as code | Terraform |
| Tests and builds | GitHub Actions |

## How Is This Project Deployed?
1. GitHub Actions runs the tests and the quality check, then builds a container image with the models and the search index inside.
2. The image is stored in Amazon ECR.
3. An AWS Lambda function runs the image behind Amazon API Gateway.
4. The web page is hosted on AWS Amplify and calls that API.

The Terraform code for the AWS parts is in the repository.

## Why Does This Project Use AWS Lambda?
Lambda scales to zero: when nobody asks a question, nothing runs and nothing is billed for it. The models and the search index are inside the container image, so no other server is needed. The price is a slow first question after a quiet time.

## Why Does This Project Not Use a Vector Database?
The whole index is about 12,500 passages. Searching all of them in memory takes milliseconds, so a vector database would add cost and one more thing to run. A managed vector store has a monthly cost even when nobody uses it. With many more documents, a vector database would make sense.

## What Was the Hardest Problem in This Project?
Telling "about the same topic" apart from "answers the question". A page about RDS restores looks close to a question about DynamoDB restores, but its steps are wrong for it. Similarity scores alone did not separate the two: nonsense text scored 0.64, while real questions started at 0.70.

A second model now scores each passage against the question, and a product check refuses an answer about another product. Google Gemini now makes the final choice, which helped most. It is not solved: the tool still answers some questions that it should refuse.

## How Much Does This Project Cost to Run?
It is built to stay in or near the AWS free tier. Lambda and API Gateway charge only when someone asks a question, no server runs all day, and Google Gemini is used within its free tier. Each visitor can ask 5 questions in 24 hours, which protects the bill.

## How Is This Project Tested, and How Accurate and Reliable Is It?
A benchmark asks questions with known answers, and also questions that the documents cannot answer. It counts how often the right passage is shown, how often a wrong one is shown, and how often the tool correctly refuses. An automatic check runs on every change and stops it if the results fall below set limits. The current numbers, including missed targets, are in the README on GitHub.

## Is This Project in Production (PRD)? Is It Production Ready?
This site is live and anyone can try it, but it is not production ready. It is a personal project that runs on free tiers.

- **It misses answers.** It still refuses some questions that its documents answer, and the wording of a question changes the result.
- **It depends on a free Gemini quota.** When Gemini is unavailable, answers are marked "Not checked".
- **It is small.** The first question after a quiet time is slow, and each visitor can ask 5 questions in 24 hours.

The test results are in the README on GitHub: https://github.com/abhishekpathakk/InfraRAG

## What Could Be Improved in This Project?
- **Find the right passage more often.** Gemini can only choose from the 25 passages that the search finds.
- **Give short, direct answers.** A language model could write them from the passages, but it can add mistakes.
- **Test with questions from real users.** The benchmark questions were written by an AI model.

## What Are the Limitations of This Project?
- **It finds passages, it does not think.** It cannot combine facts or judge your system.
- **A match is about the topic.** The passage may still not answer your exact question. "Strong document match" means that Gemini judged it a complete answer, and Gemini can be wrong.
- **It knows only its documents.** Other topics are refused.
- **The first question after a quiet time is slow,** about 20 seconds, because the search models have to load.
