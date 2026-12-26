# SREBuddy

SREBuddy answers questions from SRE engineers about Meridian, StockAdvisor, JobSearch, Northwind and the AgenticAI apps. It searches the team's wiki and SharePoint documents, and links to the ones it used. It only gives advice and never runs commands.

For now it runs on your own computer, with sample documents in place of the real wiki and SharePoint. **Don't use its answers in a real incident**: many facts in the samples are invented. Use only made-up questions too, because all developers share one database.

## Set it up

You need Python 3.11 or later, [uv](https://docs.astral.sh/uv/), Node.js 20 or later, and the Azure CLI.

1. Sign in with `az login`. Your account needs these roles:

   | Service | Role |
   |---|---|
   | Foundry account | Foundry User, formerly named Azure AI User |
   | Azure AI Search | Search Index Data Reader |
   | Cosmos DB | Cosmos DB Built-in Data Contributor |

   Whoever ran `azd provision` for this repository has the access already.

2. Create the settings. If you ran `azd provision` on this computer, they exist already. Otherwise, ask someone who did for the output of `azd env get-values`, and put these names with their values in `.env` in the root of the repository. Git ignores that file.

   ```text
   AZURE_AI_PROJECT_ENDPOINT
   AZURE_AI_CHAT_DEPLOYMENT
   AZURE_AI_JUDGE_DEPLOYMENT
   AZURE_OPENAI_ENDPOINT
   AZURE_AI_EMBEDDING_DEPLOYMENT
   AZURE_SEARCH_ENDPOINT
   AZURE_COSMOS_ENDPOINT
   AZURE_COSMOS_DATABASE
   ```

3. Install the packages of the web page:

   ```bash
   cd agents/10.srebuddy-rag-langgraph/src/frontend
   npm ci
   ```

   `uv` installs the Python packages by itself the first time you use it.

## Run it

Start the backend in one terminal:

```bash
cd agents/10.srebuddy-rag-langgraph/src/backend
uv run --group srebuddy uvicorn srebuddy.api:app --host 127.0.0.1 --port 8000
```

Start the web page in another:

```bash
cd agents/10.srebuddy-rag-langgraph/src/frontend
npm start
```

Then open <http://localhost:3000>. For a first try, ask "How do I restart a Space?" Conversations and ratings are deleted after 30 days.

Run all other Python commands from `src/backend` too. To ask without the web page:

```bash
uv run --group srebuddy python -m srebuddy.ask "How do I restart a Space?"
```

## Load the documents

The shared index already holds the samples, so you only need this after changing them. One person does it, from the `main` branch. Loading also needs the roles Search Index Data Contributor and Search Service Contributor.

```bash
uv run --group srebuddy python -m srebuddy.ingest wiki
uv run --group srebuddy python -m srebuddy.ingest sharepoint
```

Only new, changed and deleted documents are processed. If a document is reported as failed, run the command again. If one is blocked because it seems to contain a password, remove the password. If it was a mistake, approve the document:

```bash
uv run --group srebuddy python -m srebuddy.ingest approve wiki general/example.md
```

## Test and evaluate it

| Command, after `uv run --group srebuddy` | What it does | Uses Azure |
|---|---|---|
| `python -m pytest` | Tests the code in a few seconds | No |
| `python -m evals.ingestion` | Adds, changes and deletes test documents in the shared index, and removes them afterwards. Needs the roles for loading | Yes |
| `python -m evals.retrieval` | Checks that the right documents are found | Yes |
| `python -m evals.report --runs 3` | Runs everything and compares it with the targets, in about 15 minutes. Needs the roles for loading | Yes |
| `python -m evals.report --only Q02,Q08` | Asks only some of the questions, to find a problem | Yes |
| `python -m evals.ratings` | Shows what users thought of the answers. Add `--drafts` to write draft test questions from low ratings | Yes |

The report writes all answers to `.drafts/evaluation.md`, which Git ignores. Read the failures there, because the model that judges the answers can be wrong too.

**The evaluation doesn't pass yet.** On 26 December 2026, 93.1% of the answers contained only statements from the documents, and the target is 95%. All other targets were met. This one must be met before the SRE team uses SREBuddy.

## If something goes wrong

| What you see | What to do |
|---|---|
| "Missing setting ..." | Add that name to `.env`, see step 2 above |
| "Run `az login`, then ask again." | Sign in again. If it still appears, check that `az account show` names the right subscription |
| "The backend isn't running." | Start it in its own terminal |
| "I can't reach the document index." | Check your network connection and your role on Azure AI Search |
| "Something went wrong." | Read the backend's terminal |
| A port is already in use | Stop the other program. The ports 3000 and 8000 are fixed |

## Where to find things

| Path | What it is |
|---|---|
| `_docs/PLAN.md` | What SREBuddy must do, and its targets |
| `_docs/DESIGN.md` | How it works, and why |
| `_docs/IMPLEMENTATION.md` | How the code is built |
| `_docs/SAMPLE_DATA.md` | Which facts in the samples are real and which are invented |
| `data/` | The sample documents and the test questions |
| `src/backend/`, `src/frontend/` | The code |
