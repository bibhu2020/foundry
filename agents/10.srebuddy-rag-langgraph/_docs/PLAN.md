# SREBuddy: business requirement

Status: **final**, 25 December 2026

## Purpose

SREBuddy assists the SRE team in the day-to-day troubleshooting of application incidents. An engineer asks a question and gets a summarized answer based on the team's own documents.

## Where the knowledge is

- **SharePoint:** design documents and artifacts
- **Wiki:** troubleshooting guides and SOPs

## Applications supported

Meridian, StockAdvisor, JobSearch, Northwind, and the AgenticAI apps (News, Options and Remedy).

## What is needed

1. **Ingestion:** a separate pipeline for SharePoint and for the wiki. Each picks up new, changed and deleted documents and keeps a vector database in Azure AI Search up to date. Outdated documents are not offered as current guidance. Information in diagrams and other images is included. Two safeguards apply:
   - A document that contains a password or key is not added, any older version is removed, and it is reported. A person can approve a document that was blocked by mistake.
   - If more than 20% of the documents would be deleted in one run, the run stops and asks a person to confirm.
2. **Retrieval:** find the documents in the vector database that are relevant to the engineer's question.
3. **Answer:** turn what was found into a clear, summarized answer with links to the documents used. Commands are copied exactly. If the documents don't have the answer, say so.
4. **User interface:** a web page where engineers ask questions, read the answers and ask follow-up questions. If a question is too vague to search, SREBuddy asks one short question for the missing details, such as the application or the error message. It asks only once, and then searches with what it has. Each user can see and continue their own earlier conversations. Long conversations are shortened from time to time: a concise summary replaces the older messages. Conversations are kept for 30 days after their last use, and ratings for 30 days. Passwords and keys in a question are removed before it is sent to a model or saved.
5. **Evaluation**, of two types:
   - **By the developers:** test the application while building it, before anyone relies on it.
   - **By the users:** SREs rate the answers they get, on the web page.

SREBuddy gives advice only. It doesn't run commands or read live alerts and logs.

## Evaluation

| | Developer evaluation | User evaluation |
|---|---|---|
| Who | The engineers building SREBuddy | The SREs using it |
| When | While building, after each change and before each release | Whenever they get an answer |
| How | A fixed set of test questions with known answers | A rating of 1 to 5 stars on the web page |
| Tells us | Whether the application meets its targets | Whether the answers help with real problems |

### Developer evaluation

**What to measure**

| Area | Question to answer | Target |
|---|---|---|
| Ingestion | Do new, changed and deleted documents show up correctly in the vector database? | 100% |
| Retrieval | Is the right document among the top 5 results? | 95% |
| Correctness | Does the answer match the expected answer? If the documents don't cover the question, does it say so? | 90% |
| Grounding | Is everything in the answer supported by the documents found? | 95% |
| Commands | Are commands copied exactly from the documents? | 100% |
| Outdated documents | Is outdated guidance never offered as current? | 100% |
| Speed | How long does an answer take? | 95% of answers in under 15 seconds |

Harmful advice, such as a step that loses data, fails the evaluation whatever the averages are. An answer that is only incomplete, or that gives just links, counts as a mistake in correctness.

Correctness is also shown separately for questions that the documents answer and for those they don't.

**Components**

| Component | Purpose |
|---|---|
| Question set | At least 30 test questions, each with its expected answer and, where there is one, its source document. At least 10 are questions the documents can't answer. Also includes follow-up questions, vague questions, questions answered only by an image, and questions where a wrong answer is dangerous |
| Ingestion check | Adds, changes and deletes documents, then checks the vector database |
| Retrieval evaluation | Compares the documents found with the expected document |
| Answer evaluation | An AI model acting as judge scores correctness and grounding. Code checks commands, outdated documents and speed |
| Report | Shows each result against its target, and pass or fail overall |

Run it after every change to ingestion, retrieval or the answer step, and before each release.

### User evaluation

- The user rates an answer from 1 to 5 stars, where 5 is best.
- The rating is saved with the question, the answer and the documents used.
- The developers review low-rated answers to find what to improve, and add those questions to the test questions.

## Technology choices

- Backend: LangChain and LangGraph. Retrieval and answer can form one LangGraph workflow.
- Frontend: Node.js + ExpressJS
- Storage: Azure Cosmos DB for the ingestion state, conversations and ratings

## Deliverables

**First: a version that runs locally**

This version is done when every deliverable below works and the developer evaluation meets its targets on the sample documents.

| # | Deliverable |
|---|---|
| 1 | Sample documents that stand in for SharePoint and the wiki |
| 2 | SharePoint ingestion pipeline, reading the sample documents |
| 3 | Wiki ingestion pipeline, reading the sample documents |
| 4 | Vector database in Azure AI Search, filled by both pipelines |
| 5 | LangGraph workflow that retrieves documents and writes the answer |
| 6 | Web user interface, including each user's conversation history and the user evaluation with star ratings |
| 7 | Developer evaluation: question set, ingestion check, retrieval evaluation, answer evaluation and report |
| 8 | Instructions to set it up, run it and evaluate it locally |

**Later**

| # | Deliverable |
|---|---|
| 9 | Pipelines connected to the real SharePoint and wiki, and the developer evaluation repeated with real questions |
| 10 | Workflow registered in Foundry |
| 11 | Web page hosted for the SRE team, with sign-in |
