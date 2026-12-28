# AppVitals

AppVitals shows the health and compliance of 42 applications in one place. It collects data from six systems (IcM, SLO, Azure DevOps, S360, governance and web compliance), calculates scores from 0 to 100, explains every lost point, and writes drafts of weekly and monthly reports that a person reviews.

For now it runs on your own computer, with made-up data and simulated systems. **Don't connect real systems**: security and privacy must approve that first. All developers share one database, so you all see the same data, reports and feedback.

## Set it up

You need Git, Python 3.11 or later, [uv](https://docs.astral.sh/uv/), Node.js 20 or later, and the Azure CLI. Clone the repository with Git. A downloaded ZIP file doesn't work, because AppVitals saves its Git version with each result.

1. Sign in with `az login`. Your account needs these roles:

   | Service | Role |
   |---|---|
   | Foundry account, for the models | Foundry User, formerly named Azure AI User |
   | Cosmos DB | Cosmos DB Built-in Data Contributor |

   Whoever ran `azd provision` for this repository has the access already. That command also creates the five `appvitals-` containers.

2. Create the settings. If you ran `azd provision` on this computer, they exist already. Otherwise, ask someone who did for the output of `azd env get-values`, and put these names with their values in `.env` in the root of the repository. Git ignores that file.

   ```text
   AZURE_AI_PROJECT_ENDPOINT
   AZURE_AI_CHAT_DEPLOYMENT
   AZURE_AI_JUDGE_DEPLOYMENT
   AZURE_COSMOS_ENDPOINT
   AZURE_COSMOS_DATABASE
   ```

3. Install the packages of the web app, from the root of the repository:

   ```bash
   cd agents/12.appvitals-mcp-langgraph/src/frontend
   npm ci
   ```

   `uv` installs the Python packages by itself the first time you use it.

4. Check it, without Azure services and without cost:

   ```bash
   cd agents/12.appvitals-mcp-langgraph/src/backend
   uv run --group appvitals python -m pytest tests
   ```

## Run it

You need three terminals. Start each one in the root of the repository.

1. The six simulated systems:

   ```bash
   cd agents/12.appvitals-mcp-langgraph/src/backend
   uv run --group appvitals python -m simulated.servers
   ```

2. The backend:

   ```bash
   cd agents/12.appvitals-mcp-langgraph/src/backend
   uv run --group appvitals uvicorn appvitals.api:app --host 127.0.0.1 --port 8200
   ```

3. The web app:

   ```bash
   cd agents/12.appvitals-mcp-langgraph/src/frontend
   npm start
   ```

Then open <http://localhost:3200>. Stop each program with Ctrl+C.

The database holds data already. After the start, the backend collects what is due, which takes about a minute. It also writes missing reports. That takes a few minutes and costs a few cents.

| Page | What you can do there |
|---|---|
| Portfolio | Compare all applications, and filter them. Click a name for its scores, the reason for every lost point, trends and open items |
| Reliability | See incidents, error budgets and repeat incidents |
| Compliance | See what is overdue or due soon |
| Changes | See what got better or worse in 7 days |
| Quality | See when each source was read, and what is missing or unknown. Accept or reject data that looks suspicious |
| Reports | Review, change, approve and withdraw reports, and give stars |

**The security role:** vulnerabilities are hidden by default. To see them, stop the backend and start it with `APPVITALS_ROLE=security` in front of `uv run`.

**Only one backend collects.** If another developer's backend is running, yours only shows data. When that one stops, yours takes over within a few minutes.

## Useful commands

Run them from `src/backend`, with `uv run --group appvitals` in front of them.

| Command | What it does |
|---|---|
| `python -m simulated.servers --problem s360=empty` | A source with a problem: `empty`, `error` or `slow` |
| `python -m appvitals.plans` | Lists the collection plans and whether they are approved |
| `python -m appvitals.plans approve icm` | Shows a plan, and asks before it approves it. A changed plan isn't used until then |
| `python -m appvitals.reports recreate 2026-W51 weekly_commerce` | Writes a report again. Stop the backend first |
| `python -m evals.feedback` | Lists low ratings and scores that users reported as wrong |

### Load the data again

The made-up data was loaded on 27 December 2026 and has records for 4 more weeks, until 24 January 2027. After that, nothing new happens in it, so load it again. One person does it for everybody, with all backends stopped:

```bash
uv run --group appvitals python -m simulated.load --replace
```

This **deletes all data of AppVitals at once, without asking, also reports and feedback**. It then loads 13 weeks up to today, which takes about 30 minutes. If it stops halfway, run it again.

### Add another source

You can try it with a small test source. The AI drafts the plan, which costs less than a cent.

1. Start the servers with `python -m simulated.servers --with-test-source`.
2. List the tools of the new server:

   ```bash
   uv run --group appvitals python -m appvitals.draft_plan --source test --server http://127.0.0.1:8207/mcp --schedule hourly
   ```

3. Let the AI draft a plan for one tool:

   ```bash
   uv run --group appvitals python -m appvitals.draft_plan --source test --server http://127.0.0.1:8207/mcp --schedule hourly --tool list_items --ids-argument services --arguments '{"days": 30}'
   ```

4. Read `data/plans/test.yaml`, and correct it if needed.
5. In `data/catalog.yaml`, add the ID in the new source to the applications, in the same form as their other IDs. The test source knows `test-checkout`, `test-search`, `test-portal`, `test-routes` and `test-chat`.
6. Approve the plan with `python -m appvitals.plans approve test`, and restart the backend.

The source then appears on the pages of these applications and under Quality. It doesn't change any score. To undo the trial, delete `data/plans/test.yaml`, and take the changes in `catalog.yaml` and `approvals.json` back.

## Test and evaluate it

| Command, after `uv run --group appvitals` | What it does | Costs |
|---|---|---|
| `python -m pytest tests` | Tests the code | Nothing |
| `python -m evals.report tests collecting scores` | The tests, and two checks against a second, separate calculation. Run it after every change | Nothing |
| `python -m evals.safety --free` and `python -m evals.reports --free` | The parts of these checks that need no AI. Run them after every change, too | Nothing |
| `python -m evals.report` | Everything. Start the simulated systems and the backend first, because it also measures their speed | About 0.50 US dollars |
| `python -m evals.report reports` | Only one part: `tests`, `collecting`, `scores`, `safety`, `drafting`, `reports` or `speed` | At most 0.40 US dollars |

The results are in `.results/report.md`, and all mistakes in the other files there. Git ignores that folder. Read the mistakes, because the model that judges the texts can be wrong too.

**The last full run, on 28 December 2026, met 47 of 48 targets.** This one was missed:

| Target | Result | Needed |
|---|---|---|
| Sentences of the AI texts that the data supports | 179 of 203 (88%) | 95% |

- Most of these sentences name a cause that the data doesn't state, or say "still" without knowing how it was before. A few are really wrong, such as an application that "lost points" although it gained 3. So **compare the AI texts with the figures before you approve a report.**
- An earlier run had 90%, which was accepted for the first version. The figures in the reports don't come from the AI, and all of them were right.
- The report cases were also used to improve the prompt. Expect somewhat lower results for new data.

### Try the pages by hand

No program checks the pages. After changes to them, try this with the mouse, and once with only the keyboard:

1. Filter the portfolio, open an application, and follow a lost point to its record.
2. Press "Refresh now", and report a score as wrong. `python -m evals.feedback` shows your comment.
3. Start the servers with `--problem s360=empty`, press "Refresh now" for some applications, and look at Quality. Reject the suspicious data there.
4. Change a number in a report draft. Saving must be refused. Undo it, approve the report, give stars, and withdraw it.
5. Compare the pages for `everyone` with those for the security role: the first must not show any vulnerability.

## If something goes wrong

| What you see | What to do |
|---|---|
| "Missing setting ..." | Add that name to `.env`, see step 2 above |
| "Run `az login`, then try again." | Sign in again. If it still appears, check that `az account show` names the right subscription |
| "The backend isn't running." | Start it in its own terminal |
| "Another AppVitals is collecting" | Use that one, or stop it and wait 5 minutes |
| "The data isn't available at the moment." | Check your network connection and your role on Cosmos DB |
| Sources can't be read, or scores are "stale" | Start the simulated systems. The backend tries again after 15 minutes, or press "Refresh now" |
| "This text was left out" in a report | The AI's text didn't pass the checks twice. Write it yourself, or leave it empty |
| "No start date from the database" | The simulated systems can't reach the database. Check `az login`, and start them again |
| "Something went wrong. Check the backend log." | Read the backend's terminal |
| A port is already in use | Stop the other program. The ports 3200, 8200 and 8201 to 8207 are fixed |

## Where to find things

| Path | What it is |
|---|---|
| `_docs/PLAN.md` | What AppVitals must do, and its targets |
| `_docs/DESIGN.md` | How it works, and why |
| `_docs/IMPLEMENTATION.md` | How the code is built |
| `data/catalog.yaml` | The 42 applications and their IDs in the six systems |
| `data/rules.yaml` | Weights, limits and colors of the scores |
| `data/plans/` | How each source is read, and which plans are approved |
| `src/backend/appvitals/` | The code: `schedule.py` is a good place to start |
| `src/backend/simulated/` | The simulated systems and the made-up data |
| `src/backend/evals/`, `src/backend/tests/` | The evaluation and the tests |
| `src/frontend/` | The web app |
