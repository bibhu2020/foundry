# AICA

AICA (AI Content Analyzer) reads finished conversations of two website assistants, Ask Microsoft and Store Assistant. It replaces personal data with tags such as `[PERSON]`, finds out what customers wanted and whether they got it, and shows the results in a web app: weekly reports, a review list, leads, and a chat for managers.

For now it runs on your own computer, with made-up conversations. **Don't load real customer data**: privacy and legal must approve that first. All developers share one database, so you all see the same results.

## Set it up

You need Python 3.11 or later, [uv](https://docs.astral.sh/uv/), Node.js 20 or later, and the Azure CLI.

1. Sign in with `az login`. Your account needs these roles:

   | Service | Role |
   |---|---|
   | Foundry account, for the models and Azure Language | Foundry User, formerly named Azure AI User |
   | Cosmos DB | Cosmos DB Built-in Data Contributor |

   Whoever ran `azd provision` for this repository has the access already. That command also creates the five `aica-` containers.

2. Create the settings. If you ran `azd provision` on this computer, they exist already. Otherwise, ask someone who did for the output of `azd env get-values`, and put these names with their values in `.env` in the root of the repository. Git ignores that file.

   ```text
   AZURE_AI_PROJECT_ENDPOINT
   AZURE_AI_CHAT_DEPLOYMENT
   AZURE_AI_JUDGE_DEPLOYMENT
   AZURE_OPENAI_ENDPOINT
   AZURE_COSMOS_ENDPOINT
   AZURE_COSMOS_DATABASE
   ```

3. Install the packages of the web app:

   ```bash
   cd agents/11.aica-langgraph/src/frontend
   npm ci
   ```

   `uv` installs the Python packages by itself the first time you use it.

## Run it

Start the backend in one terminal:

```bash
cd agents/11.aica-langgraph/src/backend
uv run --group aica uvicorn aica.api:app --host 127.0.0.1 --port 8100
```

Start the web app in another:

```bash
cd agents/11.aica-langgraph/src/frontend
npm start
```

Then open <http://localhost:3100>.

| Page | What you can do there |
|---|---|
| Reports | Read the four reports of a week, open the conversations behind them, and give stars |
| Review list | Confirm or correct results that the AI wasn't sure about. They don't count before that |
| Leads | See who wants to buy and agreed to be contacted |
| Chat | Ask about the conversations, such as "Which products got the most complaints last week?" |

**Check the filters of a chat answer.** They stand under "Figures behind this answer". The chat sometimes chooses a wrong one, and the number in the answer is then wrong too.

If you see personal data in a conversation, press "Remove" on its page.

## Collect and analyze conversations

Run all Python commands from `src/backend`, and put `uv run --group aica` in front of them. **Analyzing costs money:** about 1 US dollar for the 120 samples. A run stops at 15 US dollars.

| Command | What it does |
|---|---|
| `python -m aica.collect` | One run: analyzes new and changed conversations, follows deletions, and writes the reports that are due |
| `python -m aica.collect --watch` | A run every 15 minutes, until you stop it with Ctrl+C |
| `python -m aica.collect --continue` | Goes on after a stop at the cost limit |
| `python -m aica.collect --retry <key>` | Tries a conversation again that was set aside or held back |
| `python -m aica.collect --confirm-deletes <bot>` | Confirms that many conversations of a bot were deleted on purpose |
| `python -m aica.collect --again` | Analyzes everything again that no person has reviewed. Costs as much as the first time |

A run without new conversations and without a due report costs nothing.

### Load the samples again

The database already holds the 120 labeled samples. Conversations and their results are deleted 90 days after the conversation ended, so they have to be loaded again some day. One person does it for everybody:

```bash
uv run --group aica python -m samples.load --labeled-only --replace
uv run --group aica python -m aica.collect
```

The first command asks before it **deletes all results, reviews, reports and ratings**. The second analyzes the samples and costs about 1 US dollar.

## Test and evaluate it

| Command, after `uv run --group aica` | What it does | Costs |
|---|---|---|
| `python -m pytest tests` | Tests the code in a few seconds, without Azure | Nothing |
| `python -m evals.report tests collecting` | The tests, and whole runs with a made-up bot in the real database. Its data is removed afterwards | Nothing |
| `python -m evals.report` | Runs everything and shows each target with its result | About 2 US dollars |
| `python -m evals.report chat` | Only one part: `tests`, `collecting`, `labels`, `weekly` or `chat` | A part of that |
| `python -m evals.ratings` | Lists the ratings of 1 or 2 stars, to find new test cases | Nothing |
| `python -m samples.make --show` | Writes the 120 samples with their labels to `.results/labeled.md`, for reading | Nothing |

The report writes all mistakes to `.results/`, which Git ignores. Read them, because the model that judges the texts can be wrong too.

**The evaluation doesn't pass yet** (26 December 2026):

- **The labels aren't confirmed.** A person must read the 120 samples, correct wrong labels, and set `checked` to `true` in `data/_eval/labels.jsonl`. Until then, the report doesn't measure the targets for intent, outcome, mood, feedback, buying interest and claims.
- **The chat misses two targets.** 88.6% of its answers were right, and the target is 90%. 88.0% of the answers had the right links, and the target is 100%.

## If something goes wrong

| What you see | What to do |
|---|---|
| "Missing setting ..." | Add that name to `.env`, see step 2 above |
| "Run `az login`, then try again." | Sign in again. If it still appears, check that `az account show` names the right subscription |
| "The backend isn't running." | Start it in its own terminal |
| "The data isn't available at the moment." | Check your network connection and your role on Cosmos DB |
| "Another run is active." | Wait until it is finished. After a crash, wait 10 minutes |
| "Paused at the cost limit" | Find out why it was so much, then use `--continue` |
| "Something went wrong." | Read the backend's terminal |
| A port is already in use | Stop the other program. The ports 3100 and 8100 are fixed |

## Where to find things

| Path | What it is |
|---|---|
| `_docs/PLAN.md` | What AICA must do, and its targets |
| `_docs/DESIGN.md` | How it works, and why |
| `_docs/IMPLEMENTATION.md` | How the code is built |
| `data/` | The made-up conversations, their labels, the test questions, the product pages and lists |
| `src/backend/aica/` | The code: `collect.py` is a good place to start |
| `src/backend/evals/`, `src/backend/samples/` | The evaluation, and the program that made the samples |
| `src/frontend/` | The web app |
