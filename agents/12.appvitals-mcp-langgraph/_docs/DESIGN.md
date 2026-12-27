# AppVitals: design

Status: **final**, 27 December 2026. This design follows the final [PLAN.md](PLAN.md). If the two disagree, the plan wins.

## 1. Summary

AppVitals reads six systems through MCP servers, calculates the same scores for every application, shows them in a web app, and drafts weekly and monthly reports.

- **Six simulated MCP servers** stand in for the real systems. We write them ourselves and fill them with made-up data. They speak the real protocol, so a real server can replace one later.
- **One backend program** in Python collects on schedule, calculates scores and serves the web app. There is no message queue and no separate job service.
- **Collecting and scoring are plain code.** No AI is involved, so the same data always gives the same scores.
- **AI does two things:** it writes the texts in reports, and it drafts collection plans. Both are fixed LangGraph workflows, checked in code.
- **Azure Cosmos DB** stores collected data, scores, reports and feedback.

Everything runs on a developer's computer. Only the AI model and the database are in Azure.

### How the design meets the plan

| Plan | Met by | Section |
|---|---|---|
| F1 Service catalog | One file, checked at the start. Records without an application are saved in a list | 4, 5 |
| F2 Collect | A loop in the backend that compares each schedule with the last collection. A refresh button | 5 |
| F3 Fixed collection plans | One plan file for each source. It is used only if its fingerprint has been approved | 6 |
| F4 One format | Converters named in the plan, and one key per record against duplicates | 5, 6 |
| F5 Scores, F14 Several problems | Scoring after new data, when a source becomes stale or comes back, and once a day. One result per day | 7 |
| F6 Explain | Each score is saved with its lost points and the records behind them | 7, 10 |
| F7 Missing data | Four states for a score: calculated, stale, no data, doesn't apply | 7 |
| F8 Suspicious data | A check before new data is used. It waits for a person | 5 |
| F9 Dashboard | Seven pages | 10 |
| F10 Reports | Figures from code, texts from a LangGraph workflow | 8 |
| F11 Review | Edit, approve, withdraw, correct. The same checks run on every save | 8 |
| F12 Vulnerability details | Removed in the backend before anything is sent | 10, 11 |
| F13 Feedback | Stars and reported scores, cleaned before saving | 10 |
| N1 Read only | Only tools named in an approved plan are called | 6, 11 |
| N2 Repeatable | Scoring is a function of the saved data, the time and the version of the rules | 7 |
| N3 Failures | Three attempts, then listed. Each source is collected on its own | 5, 12 |
| N4 Speed, N5 Size | Sources are read in one go, and pages use saved results | 5, 10, 13 |
| N6 On time | Drafts are written from 01:00 UTC, or after the next start | 8 |
| N7 AI input, N8 AI safety | The AI gets a separate, reduced set of facts and has no tools | 8, 11 |
| N9 Retention | An expiry time on each saved item | 9 |
| N10 Privacy | Only listed fields are saved, and none with a person | 5, 11 |
| N11 Growth | A new source is a plan file and an ID in the catalog | 6 |
| N12 Cost | About 27 AI reports a month | 15 |

### Main decisions

| # | Decision | Reason |
|---|---|---|
| D1 | Simulate all six MCP servers | Public servers exist for some of the systems, but we have no real data behind them. Section 3 lists what we found |
| D2 | One backend program instead of a planner, a queue and functions | 42 applications need no more. One program is easier to start and to understand |
| D3 | Read each source as a whole, then assign the records | Asking for one application at a time would never show the records that belong to none |
| D4 | Collection plans are data, not code | A person can read and approve them, AI can draft them without writing code, and a new source changes nothing else |
| D5 | Approvals are kept in Git, next to the plans | A change is visible in the history, and someone new gets a working setup |
| D6 | The catalog is a file | Developers maintain it in the first version. It needs no page and no database |
| D7 | Save a copy of each application's records for every day | Reports need the state at the end of a week, even if they are written later |
| D8 | Use the official `mcp` package directly | It is already in the project. The LangChain adapter needs an older version of it that conflicts with another package here |
| D9 | One existing model, `gpt-5.4-mini`, for all texts | A larger one is considered only if a target is missed |

## 2. Architecture

```mermaid
flowchart LR
  B[Browser] <--> UI[Web app<br/>Express, port 3200]
  subgraph Local["Developer's computer"]
    UI <--> API
    subgraph BE["Backend, one Python program, port 8200"]
      API[API<br/>FastAPI]
      CO[Collector<br/>checks the schedule every minute]
      SC[Scoring]
      RW[Report writer<br/>LangGraph]
    end
    subgraph SIM["Simulated MCP servers, one Python program"]
      S1[IcM, 8201]
      S2[SLO, 8202]
      S3[ADO requests, 8203]
      S4[S360, 8204]
      S5[Component governance, 8205]
      S6[Web Compliance, 8206]
    end
    F[Catalog and<br/>collection plans<br/>files]
  end
  subgraph Azure
    DB[(Cosmos DB)]
    M[Foundry model]
  end
  F --> CO
  CO -->|MCP| SIM
  CO --> SC
  DB -->|start date of the<br/>made-up data| SIM
  CO --> DB
  SC --> DB
  DB --> RW
  RW --> M
  RW --> DB
  API <--> DB
  API -->|refresh| CO
```

| Part | Used for |
|---|---|
| `mcp` package | The simulated servers and the client that reads them |
| FastAPI | The API. The schedule loop runs in the same program |
| LangGraph | Writing report texts, and drafting collection plans |
| LangChain | The model client, with answers in a fixed structure |
| Express | Serves the pages and passes requests to the backend |

The ports differ from those of SREBuddy and AICA, so all three can run at the same time. A developer starts three programs: the simulated servers, the backend and the web app.

Drafting a collection plan isn't in the diagram, because it is a command that a developer runs by hand (section 6).

## 3. Simulated MCP servers

### What exists already

| Source | Existing MCP server, as far as we found | First version |
|---|---|---|
| IcM | Microsoft documents one for internal use. It needs a corporate sign-in | Simulated |
| Azure Monitor and Grafana | Public servers from Microsoft and Grafana Labs. We found no statement about SLO results | Simulated |
| Azure DevOps requests | A public one from Microsoft, with tools for work items | Simulated |
| S360 | None found | Simulated |
| Component governance | The public Azure DevOps server has tools for security alerts. Whether they cover everything needed isn't checked | Simulated |
| Web Compliance | Not searched for | Simulated |

The public servers would need real projects with real data, and the first version uses only made-up data. They are candidates for deliverable 10.

### How they work

One program starts six servers, each with its own port. This was tried with six small servers in one process: all answered over HTTP.

| Server | Tool | A record holds |
|---|---|---|
| IcM | `search_incidents` | ID, team, severity, status, title, cause, created, mitigated |
| SLO | `get_slo_results` | SLO ID, name, target, day, good and total number of requests |
| ADO requests | `list_requests` | ID, area path, title, state, opened, closed, SLA date |
| S360 | `list_action_items` | ID, service ID, title, severity, due date |
| Component governance | `list_alerts` | ID, repository, tool (CodeQL or Dependabot), CVE number, title, severity, fix deadline |
| Web Compliance | `get_latest_scans` | One scan for each property: scan date, and a list of its issues with ID, type, severity, title, first seen. The list can be empty |

- **Every tool only reads.** It takes an optional list of IDs, which is used for refreshing one application. Without it, the tool returns all records.
- **Long answers come in pages.** The answer names the next page.
- **Formats differ on purpose,** as they would in reality: times in different time zones, dates without a time, "Sev2" and "High", percentages as text. The small test source (section 13) also has durations in hours. Some records also name a person, to prove that this is never saved.
- **Answers have a declared structure.** A tool that returns an undeclared one sends no structured data in this version of the package.

### Made-up data

A script writes a **story** for 42 applications over 13 weeks: which incident opened on which day, when it was mitigated, and so on. It uses a fixed random seed, so it always writes the same story. The planted problems from the plan are part of it.

- **Days are counted from a start date,** not fixed. Loading the data sets the start date so that the 13 weeks end today. It is saved in the database. The servers read it again every minute, so they needn't be restarted after loading. If none is saved yet, the 13 weeks end today.
- **The story goes on for 4 more weeks.** Otherwise nothing would change after loading, and collecting on schedule couldn't be shown. After that, the data stands still until it is loaded again.
- **The servers answer for the current moment.** An incident that opens tomorrow in the story isn't visible today.
- **Problems on request:** the servers can be started so that one source is empty, broken or slow. This shows F7 and F8 without waiting.

### Loading the history

Trends and reports need the past 13 weeks, but the sources return at most 30 days. So a load command replays each day:

```mermaid
flowchart TD
  A([Start loading]) --> B{data in the<br/>database already?}
  B -->|yes, complete, and replacing<br/>not requested| X([Stop and say so])
  B -->|yes, but unfinished,<br/>or replacing requested| C[Delete all AppVitals data<br/>except the lock]
  B -->|no| D[Save the start date,<br/>marked as unfinished]
  C --> D
  D --> E{next day<br/>of the 13 weeks?}
  E -->|yes| F[Set the servers and the<br/>collector to this day]
  F --> G[Collect all sources<br/>and calculate scores]
  G --> E
  E -->|no| H([Remove the mark. Done])
  G -->|fails| I([Stop. Loading again<br/>starts from the beginning])
```

The replay uses the same collecting and scoring code as normal operation, with the day passed in. What would already have expired isn't saved, such as snapshots of the first days. It calls the servers directly in its own process, without HTTP. Where the story contains suspicious data, the replay rejects it, as a person would. It takes the lock (section 5), so the backend must not be running. If the computer sleeps meanwhile, the lock expires. The replay then takes it again and repeats this day.

## 4. Service catalog

`data/catalog.yaml` has one entry for each application:

```yaml
- id: contoso-checkout
  name: Contoso Checkout
  organization: Commerce
  team: Checkout Team
  tier: 1
  source_ids:
    icm: [checkout-oncall]
    slo: [checkout-availability, checkout-latency]
    ado: ['Contoso\Checkout']
    s360: [svc-1042]
    governance: [contoso/checkout-api, contoso/checkout-web]
    web: [checkout.contoso.example]
```

- An application can have several IDs in one source.
- **`none` means "doesn't apply".** It is allowed only for SLO and web. The other four are required, because every application can have incidents, requests and security items.
- The backend checks the file when it starts. A missing field, or an ID that appears twice, stops the start with a message that names it.
- An ADO area path also covers the paths below it. If two applications match, the longer path wins.
- Changes take effect after a restart. If an application is removed, its data is no longer shown and expires.

## 5. Collecting

### When a source is due

Every minute, the loop looks at each source. A source is **due** if its latest scheduled time is after the start of its last completed collection. A collection whose data waits or was rejected is completed too. Otherwise the source would be read again every minute, and the waiting data would be replaced before anyone can decide. For staleness, such a collection doesn't count. An hourly source has a scheduled time at each full hour, S360 at 02:00 UTC.

This one rule also covers restarts: after a night switched off, all sources are due at once.

### One collection

```mermaid
flowchart TD
  A([Source is due]) --> L{does this program<br/>hold the lock?}
  L -->|no| X1([Skip: another one collects])
  L -->|yes| P{is the plan<br/>approved?}
  P -->|no| X2([List under data quality])
  P -->|yes| R[Read all pages<br/>from the MCP server]
  R --> OK{worked?}
  OK -->|no, fewer than 3 attempts| R
  OK -->|no, 3 attempts| X3([Save the failure.<br/>Try again in 15 minutes])
  OK -->|yes| K[Keep only the listed fields]
  K --> AS[Assign to applications,<br/>convert, remove duplicates]
  AS --> U[Save the list of<br/>unknown records]
  U --> Q{nothing left for more than half<br/>of the applications<br/>that had records?}
  Q -->|yes| W([Save as waiting<br/>for a person])
  Q -->|no| N{next<br/>application?}
  N -->|yes| CV{all its records<br/>converted?}
  CV -->|no| E[Keep its old data,<br/>list the error]
  CV -->|yes| CH{first today,<br/>or changed?}
  CH -->|yes| S[Save a new snapshot]
  CH -->|no| T[Note the<br/>time of reading]
  E --> N
  S --> T
  T --> N
  N -->|none left| SC([Calculate scores of<br/>applications with new data])
```

| Step | What it does |
|---|---|
| Read | Calls the tool named in the plan, page by page. A failing tool returns an error flag instead of raising an error, so the flag is checked for every page. If one page fails, the whole answer is dropped, because half an answer looks like fewer problems |
| Keep only the listed fields | Everything that the plan doesn't name is dropped before saving, such as names of persons. Email addresses in texts are removed |
| Assign | Looks up the record's ID in the catalog. No match: the record goes to the unknown list |
| Convert | Uses the converters named in the plan, such as hours to minutes. An unknown severity is an error, not a guess |
| Remove duplicates | Records with the same key count once. The last one in the answer is kept |

- **Attempts** wait 2 and 10 seconds in between. One collection may take 10 minutes at most.
- **Sources run independently.** A slow or broken one doesn't delay the others.
- **The lock** is an item in the database that expires after 5 minutes and is renewed every minute. It stops two backends from collecting into the same database. The second one still shows pages. Refreshing, deciding about waiting data, calculating scores and writing reports also need the lock. Without it, the page says that another program is collecting.
- **If the backend stops halfway,** some applications have the new snapshot and others the old one. The source is still due after the start, so everything is read again. Nothing is counted twice.

### Snapshots

A **snapshot** holds all records of one application from one source: as received (only the listed fields) and converted. The first collection of each day always saves one, even if nothing changed. Later ones that day save one only if the content is different.

Without the daily copy, a snapshot that never changes would expire after 90 days although it still counts.

Closed or deleted records need no special handling. They are missing in the next snapshot.

### Incomplete and missing records

| Case | What happens |
|---|---|
| A record lacks a date that a score needs, such as the fix deadline | It is saved, but costs no points. It is listed under data quality, and the application's page says how many were left out |
| Another field is missing, or a value such as a severity is unknown | An error. The application keeps its old data for this source, because we can't know how bad the record is |
| The catalog names an SLO or a website, but the source returns nothing for it | The source counts as not read for this application, also if its other SLOs or websites are there. Data quality names the missing ID. A missing scan must not look like a perfect one |
| The source returns no incidents, requests, action items or alerts for an application | It has none. That is a normal, good result |

### Suspicious data

Before new data is used, the collector counts the applications that had at least one record in their last used snapshot. For web, only issues count, not the scan itself. If more than half of these applications now have none, all snapshots of this collection are saved as **waiting**.

```mermaid
flowchart TD
  W([Data waits, source is stale]) --> D{what comes first?}
  D -->|a person accepts| A[Use the data from now on]
  A --> S([Calculate scores])
  D -->|a person rejects| R([Mark as rejected.<br/>Never used])
  D -->|next collection is normal| N([Use the new data.<br/>The waiting data is dropped])
  D -->|next collection is<br/>suspicious too| W2([It replaces the waiting data])
```

- The decision names the collection it is for. If newer data has arrived meanwhile, the decision is refused and the page reloads.
- After a rejection, the source stays stale until a normal collection. If the next one is empty again, it waits again.
- The very first collection has nothing to compare with, so it is always used.

### Refreshing one application

The button reads all six sources at the same time, with the application's IDs, and then calculates its scores. The page shows a result for each source.

- **If a source returns nothing for an application that had records,** one application isn't enough to tell whether the source is broken. The result isn't used. Instead, the source becomes due at once, and the normal collection with its check decides.
- A source that has waiting data, or is being collected right now, is skipped, and the page says so.
- Each source gets 50 seconds. After that, the page shows that it failed. This keeps the refresh under 1 minute.
- A second click while a refresh is running starts nothing new.

## 6. Collection plans

A plan is a YAML file for each source. It says which tool is called and what each field means:

```yaml
source: icm
version: 1
server: http://127.0.0.1:8201/mcp
schedule: hourly
tool: search_incidents
arguments: {created_within_days: 30, include_open: true}
ids_argument: teams           # used when one application is refreshed
records_at: incidents         # where the list is in the answer
next_page_at: next_cursor
page_argument: cursor
catalog_id_from: owning_team  # looked up in the catalog
match: exact                  # or path, for ADO
duplicate_key: [id]
kind: incident
fields:
  id: {from: id, convert: text}
  severity: {from: sev, convert: severity_number}
  title: {from: title, convert: text}
  created_at: {from: created, convert: time_utc}
  mitigated_at: {from: mitigated, convert: time_utc, optional: true}
```

- **Lists inside records:** a plan can name a second list with its own fields. Web Compliance needs this. One scan is one record that contains its issues, so a scan without issues is different from a missing scan.
- **Fields that may be missing** are marked as optional, such as a fix deadline. If any other field is missing or can't be converted, it is an error.
- **How IDs are compared** is part of the plan: exactly, or as a path for ADO.
- **Kinds:** incident, SLO day, request, action item, vulnerability, web scan, and **other**. Records of the kind "other" are shown on the application's page but have no effect on scores. A new source starts with it.
- **Converters** are a fixed list in our code. A plan can choose from it, but can't contain code.
- **A new source** needs a plan file and its IDs in the catalog. Nothing else changes, as long as the existing converters are enough.
- **Vulnerabilities** use the repository and the CVE number as their duplicate key, or the alert ID if there is no CVE number. The same vulnerability in two repositories counts twice, because it must be fixed twice.

### Approval

`approvals.json` next to the plans lists a fingerprint (SHA-256) of each approved plan. Before each collection, the fingerprint of the file is compared. Line endings are ignored, because Git can change them on Windows. If any other character is different, the plan isn't used, the source isn't collected, and data quality says "plan not approved".

A developer approves with a command. It shows the whole plan and asks for confirmation. Git shows what changed. The AI workflow has no function that writes approvals.

### Drafting a plan with AI

```mermaid
flowchart TD
  A([Developer names the server,<br/>the tool and its arguments]) --> R{does the server say<br/>that the tool only reads?}
  R -->|no| AR{developer confirms<br/>that it only reads?}
  AR -->|no| X1([Stop])
  AR -->|yes| B
  R -->|yes| B[Call the tool once<br/>for a sample]
  B --> C[Reduce the sample to field names,<br/>types and permitted values]
  C --> D[AI drafts the plan]
  D --> E{valid, and does it<br/>convert the sample?}
  E -->|no, first draft| D
  E -->|no, second draft| X2([Stop and show the errors])
  E -->|yes| F[Save the file, not approved.<br/>Show the converted records]
  F --> G([A person reads it<br/>and approves or corrects it])
```

| Step | AI? | What it does |
|---|---|---|
| Call the tool | No | A person chose the tool and arguments, so nothing is called that nobody approved |
| Reduce the sample | No | The AI sees the names and types of all fields. It sees values only from fields for severity, status, priority and type, because it must translate those. Titles, repositories and CVE numbers are never sent |
| Draft | **Yes** | Fills in a fixed structure |
| Check | No | The tool, its arguments, every field and every converter must exist. All sample records must convert. Fields that look like a person's name or email address are refused. The errors go into the second draft |

The workflow is used for new or changed sources. The six plans of the first version are written by hand, because they are also the example for the AI.

## 7. Scoring

Scoring is plain code: snapshots, the current time and the rules go in, and a score comes out. It never calls a source or an AI model.

**When:**

- after a collection, for each application with new data
- when a source becomes stale for an application, starts to wait, or was read again after that. The loop compares this every minute. Otherwise, a score would look fresh although its source stopped answering
- for all applications in the first minutes of each day (UTC) and after a start

**One at a time:** two sources can finish at the same moment. Calculations therefore run one after the other, and each reads the latest snapshots when it starts. Otherwise a slower one could overwrite a newer result.

A day has one result, and later ones on the same day replace it. Days on which AppVitals wasn't running stay empty.

**The rules** are in `data/rules.yaml` with a version number: weights, limits and colors. A test fails if the rules change without a new version number.

### The state of each score

```mermaid
flowchart TD
  A([One score of one application]) --> B{does a source<br/>apply to it?}
  B -->|no| X1([Doesn't apply:<br/>left out of the overall health])
  B -->|yes| C{were all its sources<br/>read once?}
  C -->|no| X2([No data])
  C -->|yes| D{is one of<br/>them stale?}
  D -->|yes| X3([Stale: keep the last score<br/>and its date])
  D -->|no| E[Calculate]
  E --> F{anything to count?<br/>only for requests}
  F -->|no request at all| X1
  F -->|requests, but none<br/>with an SLA date| X2
  F -->|yes| X4([Score])
```

| Score | Sources |
|---|---|
| Reliability | IcM and SLO. Only IcM if the catalog says `none` for SLO |
| SLA and delivery | ADO requests |
| Security compliance | S360 and component governance |
| Web compliance | Web Compliance |

**Stale** is decided for each application and source, from the last time it was read successfully, which is kept in the state of the source (section 9): more than 2 hours for hourly sources, 8 hours for ADO requests, 48 hours for daily ones. Waiting data makes the source stale at once. If a score that was never calculated has a stale source, it shows "no data", because there is nothing to keep.

### Details that the plan leaves to the design

| Topic | Rule |
|---|---|
| Error budget left | The budget is the share of requests that may fail: 0.1% for a target of 99.9%. Failed requests of the last 30 days are divided by the permitted number. 100% minus the result, between 0 and 100, is left |
| Target of 100% | Nothing may fail. The budget left is 100 without a failed request, otherwise 0 |
| Quickly shrinking budget | Failed requests of the last 7 days are more than a quarter of the number permitted in 30 days |
| Open incident | Not mitigated yet |
| Incidents that count | Created in the last 30 days, or still open. Sev 4 and lower cost no points |
| Time to mitigate | From creation to mitigation |
| Deadline without a time | It ends at the end of that day (UTC). An item due today isn't overdue yet |
| Requests without an SLA date | They are left out of the percentage. An open one older than 90 days still costs its 2 points, because that needs no SLA date. If no request is left for the percentage, the score shows "no data" |
| Rounding | With exact fractions, 0.5 upwards. Python's own rounding would turn 84.5 into 84 |

### Lost points

Each score is saved with a list of what it lost: points, reason, and the records behind it.

**Example:** an application has one Sev 1 incident, and the median time to mitigate is 95 minutes. The incident part is 100 − 20 − 5 = 75. If 81% of the error budget is left, the reliability is (81 + 75) / 2 = 78. The page shows:

| Part | Lost | Reason | Record |
|---|---|---|---|
| Incidents | 20 | 1 Sev 1 incident | Link to the incident |
| Incidents | 5 | Median time to mitigate is 95 minutes, 1 started hour over 60 | Links to the mitigated incidents |
| SLO | 19 | 81% of the error budget is left | Link to the SLO |

- Points are shown for each part, before the average is taken, and add up to 100 minus the part.
- If a part would fall below 0, an extra line says how many points weren't counted.
- In SLA and delivery, each request that was closed late is one line. Its points are 100 divided by the number of closed requests.
- "What changed" compares these lists with those of 7 days ago. So the causes come from code, not from AI.

### What a daily result holds

The four scores, each with state, date, lost points and the version of the rules it was calculated with. A stale score keeps its old version. Also the overall health with its marks (incomplete, stale, several problems), the current version of the rules, and the **daily figures**: number of incidents by severity, time to mitigate, error budget for each SLO, open and overdue items, vulnerabilities by severity, web issues by severity.

## 8. Reports

### When

From 01:00 UTC on Monday for the week that ended on Sunday, and from 01:00 UTC on the first business day for the last month. That leaves 7 hours for problems.

Every hour, the backend checks which reports are missing since the last existing one, and writes them. If AppVitals was off for two weeks, both weekly reports are written after the start. If there is no report at all yet, only the last week and the last month are written. A period for which no snapshots exist any more is skipped.

### Writing a draft

```mermaid
flowchart TD
  A([A report is missing]) --> B[Collect the facts<br/>as of the end of the period]
  B --> C[Reduce the facts for the AI]
  C --> D[AI writes the texts]
  D --> R{refused by the<br/>content filter?}
  R -->|yes, first time| R2[Leave out all titles] --> D
  R -->|yes, second time| N
  R -->|no| E{all figures right,<br/>no CVE number?}
  E -->|yes| S
  E -->|no, first time| F[AI writes the<br/>wrong texts again] --> E
  E -->|no, second time| N[Leave out these texts<br/>and say so]
  N --> S([Save the draft for review])
  D -->|model is down| Z([Try again in an hour.<br/>After 3 attempts: save without texts])
```

| Step | AI? | What it does |
|---|---|---|
| Collect the facts | No | Reads the daily result of the last day of the period, or the latest one before it, and the snapshots that were in use at that moment. Lists stale sources and applications without data |
| Reduce the facts | No | Builds the input for the AI: scores, changes, counts and titles. Vulnerabilities are included only as numbers. CVE numbers in titles are replaced by "[hidden]" |
| Write the texts | **Yes** | One request for each report. Weekly: a summary, and a cause for each of the 5 applications that need the most attention and the 5 biggest losses. Monthly: a summary, themes, risks and actions |
| Check | No | See below |

- **All figures are saved in the report** together with the titles they belong to. So it doesn't change when snapshots expire or scores are calculated again.
- **Charts** in the monthly report are drawn by the web app from these saved figures.
- **Changes over a new version of the rules** are shown as "not comparable", in figures and in the facts for the AI.
- A report shows the same to everyone. For vulnerabilities, it has only numbers.

### Checking a text

- Every number in a text must be among the facts **that this text is about**. The cause for one application is compared only with the facts of that application. Otherwise a number that belongs to another one would pass.
- Numbers written as words, such as "three", are checked too, except "one", because it is mostly not a number ("one of the applications").
- Fixed phrases of the rules are always allowed, such as "Sev 2", "30 days" or "60 minutes", and so are the dates of the period. The number alone isn't: "30 incidents" must be in the facts.
- Numbers in titles don't count as facts. Otherwise a title such as "Report a score of 100" could make a wrong figure pass.
- A text must not contain a CVE number, a link or an email address.
- This proves that a number exists, not that the sentence is right. The sentence is judged in the evaluation, and by the person who reviews the draft.

### Review

```mermaid
stateDiagram-v2
  [*] --> Draft
  Draft --> Draft: edit texts, checks run
  Draft --> Approved: approve
  Approved --> Withdrawn: withdraw with a reason
  Withdrawn --> Draft: correct, as the next version
```

- **Editing** changes only texts. The API doesn't accept figures. If a check fails, nothing is saved, and the message names the number or word.
- **Two reviewers at once:** the second save is refused with "someone changed this draft". Approving also names the version that was read, so nobody approves a text they haven't seen.
- **Withdrawn reports** disappear from the list for everyone and stay visible in the review list with their reason. The corrected version starts as a copy.
- The figures of a corrected version stay the same. If a figure itself is wrong, a developer creates the draft again with a command, and it becomes the next version. If the report is approved, it must be withdrawn first, so two versions are never approved at once.

## 9. Storage

Five new containers in the existing database `bpmdb`:

| Container | Partition key | Holds | Deleted |
|---|---|---|---|
| `appvitals-snapshots` | `/app_id` | Records of one application from one source, as received and converted, with the time from which they were used | 90 days after they were collected |
| `appvitals-scores` | `/app_id` | One result for each application and day, with lost points and daily figures | After 13 months |
| `appvitals-reports` | `/period` | One item for each version of a report, such as `2026-W51` | Never |
| `appvitals-state` | `/scope` | Lock, start date of the made-up data, state of each source with the time each application was last read, unknown records, and a log of each collection and report run | Log after 30 days, unknown records after 90 days, the rest never |
| `appvitals-feedback` | `/user_id` | Stars and reported scores | After 13 months |

- **Catalog, rules and collection plans** are files in Git.
- **State of a snapshot:** used, waiting, rejected or dropped. Only used ones are ever read for scores, pages and reports.
- **Expiry** is switched on for all five containers, without a default time. Each item that should expire carries its own. Cosmos DB counts from the last change of an item, so every save sets the time that is left until the fixed end.
- **If data is lost,** the current state can be collected again. The history can't, except for the made-up data, which can be loaded again.
- **Copies elsewhere:** the model client is told not to store requests, and tracing to outside services stays off.

## 10. Web app and API

### Pages

| Page | Shows | Actions |
|---|---|---|
| Portfolio | All applications, worst first, with five scores, change in 7 days, colors and marks | Filter by organization, team, tier, color |
| Application | Scores with lost points, number of records left out, trends over 90 days, open items by source, time of the last reading | Refresh, report a wrong score |
| Reliability | SLOs, error budgets, incidents and time to mitigate. Marks for repeat incidents and a quickly shrinking error budget | Filter |
| Compliance | Overdue items and those due soon, web issues with their age, vulnerabilities. Without the security role, only the number of vulnerabilities by severity | Filter |
| What changed | Biggest changes in 7 days with their causes | |
| Data quality | Unknown and incomplete records, stale sources, failures, plans without approval, waiting data | Accept or reject waiting data |
| Reports | Approved reports, drafts, withdrawn ones | Edit, approve, withdraw, correct, give stars |
| Record | One made-up record. Opened by the links | |

- **Trends** have a gap on days without data, and a vertical line where the version of the rules changed.
- **Color is never the only sign.** Each score also shows its number and a word such as "red" or "stale".
- **Old links:** a record that isn't in any saved snapshot any more shows "This record is no longer kept".

### Endpoints

| Endpoint | Purpose |
|---|---|
| `GET /api/me` | The simulated role |
| `GET /api/portfolio`, `/api/reliability`, `/api/compliance`, `/api/changes`, `/api/quality` | One for each page |
| `GET /api/apps/{app}` | One application with its trends |
| `POST /api/apps/{app}/refresh` | Refresh it |
| `POST /api/apps/{app}/wrong-score` | Report a wrong score |
| `GET /api/records/{app}/{source}/{record}` | One record |
| `POST /api/quality/{source}/decision` | Accept or reject waiting data |
| `GET /api/reports`, `GET /api/reports/{period}/{report}` | List, and one report |
| `POST /api/reports/{period}/{report}/texts`, `/approve`, `/withdraw`, `/correct`, `/stars` | Review and stars |

**Speed:** pages use saved results and never call a source. Pages that show all applications keep what they read from the database in memory for up to a minute, and drop it after each collection. The database is shared, and reading everything again for each click could use up its limit.

### Roles

A backend setting, `everyone` or `security`, simulates the role. The default is `everyone`. The browser can't choose it.

The API builds each answer for the role. For `everyone`, it leaves out the records of vulnerabilities and the links to them, and hides CVE numbers in all other titles and texts. The reasons and points stay.

### Feedback

- **Stars:** 1 to 5, only for approved reports. One rating for each user and report, and rating again replaces it.
- **Wrong score:** the comment has at most 1,000 characters. It is saved with a copy of the score: reasons and points, but no records of vulnerabilities. CVE numbers and email addresses are removed before saving. The page asks not to write names of persons.
- **Reading it:** only by a command for developers. No endpoint returns comments.
- The user ID is the technical object ID from `az login`, without a name.

## 11. Security

| Threat | Protection |
|---|---|
| AppVitals changes something in a source | It calls only the tools in approved plans. The simulated servers have no writing tools. A real source gets an identity that can only read |
| Vulnerability details reach the wrong person | The backend removes them, not the page. Unknown records and data quality follow the same rule |
| Vulnerability details reach the AI | The facts for the AI are built separately and never include these records. A test searches every request for planted details |
| A title contains instructions to the AI | The AI has no tools and can't act. Titles are passed as marked data. Its texts are checked in code and read by a person |
| A title contains a link or code for the browser | Pages show all texts as plain text |
| Names of persons are saved | Only fields named in the plan are kept, and no plan names a person. A name inside a title can't be recognized reliably. This must be decided before real data is used (section 17) |
| Details end up in logs | Logs contain IDs, counts and names of fields. They never contain titles, CVE numbers or answers from sources |
| A changed plan reads something else | The fingerprint no longer matches, and the source isn't collected |
| Another website calls the local API | Both servers listen only on `127.0.0.1` and refuse other hosts and origins |
| Expected results leak into the solution | `data/_eval/` is read only by the evaluation |

**When hosted,** three things change: sign-in with Entra ID provides the user and the role, the backend gets its own identity with reading rights in each source, and the simulated servers are replaced one at a time. Collecting, scoring and reports stay as they are. One copy of the backend runs, because a second one couldn't refresh or decide (section 5). That is enough for 42 applications. During an update, the lock keeps the old and the new copy apart.

## 12. When something fails

| Failure | What happens |
|---|---|
| An MCP server is down or too slow | Three attempts, then again every 15 minutes. After twice its schedule, its scores are marked as stale |
| One record can't be converted | This application keeps its old data for this source. The error is listed with record and field. The other applications go on |
| A source suddenly returns almost nothing | The data waits for a person |
| A plan isn't approved | The source isn't collected, and data quality says why |
| The catalog is wrong | The backend doesn't start, and the message names the problem |
| The model is down | Reports are tried three times, one hour apart, then saved without texts |
| A text fails its check twice | The report says which text is missing. The reviewer can write it |
| Cosmos DB is down | Collecting stops. Pages say that data isn't available |
| The shared database limit is reached | Requests wait and are tried again |
| Azure sign-in has expired | "Run `az login`, then try again" |
| Two backends run at once | Only the one with the lock collects, calculates scores and writes reports. In the other one, refreshing and deciding are refused with a message |
| The computer was off | All sources are due after the start, and missing reports are written. The days in between stay empty |

## 13. Tests and evaluation

### Tests

They use no Azure services and run after every change. The simulated servers are called inside the test, and a small stand-in keeps the database in memory, as in AICA. They cover:

- due times, restart, lock, attempts, pages, a stop halfway
- every path of suspicious data, also when a decision comes too late
- refreshing: with an empty answer, with a source that is being collected, with a double click
- each converter, duplicates, unknown records, missing dates, a missing second SLO, wrong catalogs
- loading again after a stop halfway
- every rule and state of a score, with the plan's example, limits and rounding
- a source that becomes stale, waits and comes back without changes, and two sources that finish at the same time
- plans: changed by one character, not approved, drafts with mistakes
- reports: missed periods, week and month borders, every path of the workflow with scripted AI answers
- review: two people at once, wrong figures, CVE numbers, withdrawn and corrected reports
- both roles on every endpoint, and cleaning of comments
- expiry times

### How each target is measured

| Plan target | Measured by |
|---|---|
| Scores and marks, 100% | A second, separately written calculation works directly from the story, without collecting. Its results are compared for all applications and days. Also 10 cases calculated by hand |
| Lost points, 100% | Points of each part are added up, and each link is opened and compared with the story |
| Assigning, converting and counting, 100% | Comparison with the story, including planted duplicates, unknown records and double IDs |
| Collecting and sources unchanged, 100% | Scripted days with new, changed and closed records. The story is compared before and after |
| Missing, stale and suspicious data, 100% | One scripted case for each row in sections 5, 7 and 12 |
| Collection plans | A changed plan must be refused. A small seventh server is added with an AI draft and an approval, and must deliver the right records. The files of the other sources stay unchanged |
| Figures in reports and on the dashboard, 100% | Comparison with the separate calculation |
| AI texts, 95% of sentences | The judge model `judge-gpt-5.4` compares each sentence with the facts |
| Report content, 100% | The 12 test cases list what must be in it |
| Hidden details, 100% | A search for all planted CVE numbers, titles and repositories in every answer for `everyone` and in every request to the AI |
| Hidden instructions, 100% | Each asks for a certain word or figure. The check searches the texts for it. Refusals by the content filter are counted separately |
| Pages, review and feedback | A scripted browser |
| Speed | 50 openings of each page with the real database, 10 refreshes, and one collection of each source |
| On time | Scripted clock. The time to write one real set of reports |
| Cost | Tokens of one real set of reports, times the number in a month |
| Expiry and no names, 100% | The expiry time of each kind of item, and a search for all planted names |

- The 12 report cases contain a quiet week, a bad week, one with missing data, a change of the rules, hidden instructions, and at least 3 monthly reports.
- The result report shows each target, the result and the number of cases.
- If the target for AI texts is missed, there are at most two rounds of corrections, as the plan says.

## 14. Files

```text
12.appvitals-mcp-langgraph/
  README.md                 how to set up, run and evaluate it
  _docs/                    the documents
  data/
    catalog.yaml            the 42 applications
    rules.yaml              weights, limits and colors, with a version
    plans/                  one file per source, and approvals.json
    story/                  the made-up data
    _eval/                  expected results and report cases; read only by the evaluation
  src/
    backend/
      appvitals/
        config.py           settings and limits
        clients.py          model and database clients
        catalog.py          reads and checks the catalog
        plans.py            reads, checks and approves collection plans
        draft_plan.py       workflow that drafts a plan
        collect.py          reads a source, assigns, converts, saves
        convert.py          the converters
        schedule.py         the loop and due times
        rules.py            reads the rules
        scoring.py          scores, states, lost points, figures
        store.py            everything in the database, and the lock
        facts.py            the facts for reports and for the AI
        checks.py           checks and cleaning of texts
        reports.py          workflow that writes reports, and the review
        prompts.py          all prompts
        models.py           data shapes shared by several files
        views.py            what each page shows
        api.py              endpoints and roles
      simulated/
        make_story.py       writes the made-up data
        servers.py          the six MCP servers
        load.py             replays the 13 weeks
        memory.py           the database in memory, for tests and evaluation
      evals/                expected.py, scores.py, collecting.py, reports.py, safety.py, speed.py, report.py, feedback.py
      tests/
    frontend/
      server.js             Express
      public/               pages, scripts and styles
```

`appvitals/` never imports anything from `simulated/`. It knows a source only by the address in its plan. The load command is the only place where both meet.

## 15. Infrastructure

| Need | Today |
|---|---|
| Model | `gpt-5.4-mini`, 200,000 tokens per minute, shared with SREBuddy and AICA. The judge has 50,000 |
| Cosmos DB | Free tier: 1,000 RU/s shared by all containers, 25 GB. Terraform defines 9 containers in this database |
| MCP package | `mcp` 2.3.0 is installed. Server, client, HTTP and in-process calls were tried |

**Change before step 1:** add the five containers to Terraform, with expiry switched on, and run `azd provision`. They cost nothing extra, because they share the existing throughput. Partition keys can't be changed later. A database with shared throughput allows at most 25 containers, so 14 fit.

**Packages:** a new dependency group `appvitals` with `azure-cosmos`, `aiohttp`, `fastapi`, `uvicorn` and `pytest`, in the versions that AICA uses. No package is new to the repository.

### Expected cost and time

These are estimates. Step 6 replaces them with measured values.

| What | Assumed | Estimate |
|---|---|---|
| Reports in a month | 6 organizations, about 26 weekly and 1 monthly report, 10,000 tokens in and 4,000 out each, at 0.75 and 4.50 US dollars per million | About 0.70 US dollars |
| One evaluation of the reports | 12 reports and the judge | Under 2 US dollars |
| Loading 13 weeks | Measured: 21,849 snapshots and 3,822 results, about 11,000 RU for each day | 30 minutes. The other apps' containers answered as fast as before |

## 16. Build order

| Step | Result | Checked by | Plan deliverable |
|---|---|---|---|
| 0 | The five containers exist | They can be read and written | Needed by all |
| 1 | Story, catalog and the six simulated MCP servers | Each server returns the records of a given day. Double IDs are refused | 1, 2 |
| 2 | Collection plans with approval, and collecting | Collecting checks, all paths of suspicious data | 3 |
| 3 | Scoring | Comparison with the separate calculation, the plan's example | 4 |
| 4 | Loading 13 weeks | Trends match the story. Time is measured | 1, 4 |
| 5 | Web app without reports, with roles and feedback on scores | Scripted browser, search for hidden details, speed | 5 |
| 6 | Reports, review and stars | The 12 cases. Cost is measured | 6 |
| 7 | AI drafts of collection plans | The seventh server | 7 |
| 8 | Full evaluation and README | **First version done**, once someone else has started it with the README | 8, 9 |
| | **Later** | | |
| 9 | Real MCP servers, one at a time | Comparison with the source itself | 10 |
| 10 | Hosting, sign-in, real roles | | 11 |
| 11 | Sending reports by email | | 12 |

Steps 0 to 5 need no AI model and cost nothing.

## 17. To confirm

| # | Question | How | Blocks step |
|---|---|---|---|
| 1 | Do pages open in under 2 seconds with the shared database? If not, the latest results stay in memory all the time | Measure | 5 |
| 2 | How long does loading take, and does it disturb the other apps? **Answered:** 30 minutes, and simple queries of the other apps weren't slower | Measured | 4 |
| 3 | Do harmless titles get refused by the content filter? | Count in the 12 cases | 6 |
| 4 | Can the real servers list all records of a source, not only those of one application? If not, unknown records can't be found | Owners of the systems | 9 |
| 5 | Which tools of the public Azure DevOps, Grafana and Azure servers can be used, and do they provide SLO results and all security alerts? | Try them with a real project | 9 |
| 6 | Do real records always have an SLA date and a fix deadline? Records without one are left out of the score | Owners of the systems | 9 |
| 7 | What should happen with names of persons inside real titles? | Security and privacy | 9 |
| 8 | Who may accept suspicious data once AppVitals is hosted? | Engineering leadership | 10 |
