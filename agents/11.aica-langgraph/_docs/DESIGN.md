# AICA: design

Status: **final**, 26 December 2026. This design follows the final [PLAN.md](PLAN.md). If the two disagree, the plan wins.

## 1. Summary

AICA reads finished chatbot conversations, removes personal data, labels each conversation with an AI workflow, and shows managers weekly reports and a chat.

- **Collecting** runs every 15 minutes. It finds finished conversations, masks them and passes them to the analysis.
- **The analysis** is a fixed LangGraph workflow with up to three AI steps per conversation.
- **Figures always come from code.** AI labels conversations and writes text. It never counts.
- **Azure Cosmos DB** stores the masked conversations, results, reports and ratings.
- **The backend** is Python with LangGraph and FastAPI. **The web app** is Node.js with Express.

Everything runs on a developer's machine first. The models, the masking service and the database are in Azure.

### How the design meets the plan

| Plan | Met by | Section |
|---|---|---|
| F1 Collect | A run every 15 minutes, a checkpoint and a start date | 3 |
| F2 No duplicates | One record per conversation, and a hash of its content | 3 |
| F3 Mask personal data | Our own rules plus Azure Language, before any AI model and before saving. A button removes a conversation if something was missed | 4, 8 |
| F4 Analyze every conversation | The `analyze` step | 5 |
| F5 Product feedback, F6 Sales leads | The `find_feedback_and_leads` step; the lead score and the consent rule are in code | 5 |
| F7 Check answers | The `check_answers` step | 5 |
| F8 Uncertain results | The `validate` step and the review page | 5, 8 |
| F9 Weekly reports | Figures computed in code, text written by a model and checked | 6 |
| F10 Chat for managers | A second fixed workflow over the stored results | 7 |
| F11 Web app, F12 Ratings | Express pages, FastAPI endpoints, stars | 8 |
| F13 Failures | Three attempts, then set aside. Refused by the content filter: set aside at once | 3, 11 |
| N1 Bots stay unchanged | The code that reads the source has no write function; read-only role when hosted | 3, 10 |
| N2 Privacy | Unmasked text exists only in memory | 4, 10 |
| N3 Retention | An expiry time on every item, and a daily comparison with the source | 3, 9 |
| N4 Safety | No tools, fixed label lists, checks in code | 10 |
| N5 Speed | 10 conversations at a time; reports built on Monday from 01:00 UTC | 3, 6, 12 |
| N6 Cost | The cost is added up during a run, and the run stops at the limit | 3 |
| N7 Growth | One small function per bot translates its format | 3 |
| N8 Safe deletion | The 20% check for each bot before anything is deleted | 3 |

### Main decisions

| # | Decision | Reason |
|---|---|---|
| D1 | Fixed workflows, not agents that choose their own steps | Predictable, cheaper and easier to test. The conditions for each step are known in advance |
| D2 | Code computes every figure | Models miscount. The plan requires report figures that match the results exactly |
| D3 | Mask before the workflow starts, not inside it | The workflow's state and logs then never hold unmasked text |
| D4 | Our own rules and Azure Language together | A test on five made-up messages showed that the service finds names and addresses, but missed a subscription ID and part of an order number |
| D5 | No message queue. The database remembers what is done | One program does the work. A queue can be added when hosted, if one isn't enough |
| D6 | Three results of a conversation (labels, feedback, answer check) are saved together | A half-analyzed conversation can never appear in a report |
| D7 | The chat filters stored results; there is no vector search | About 1,000 short records can be filtered directly. A vector search would be one more part to keep up to date |
| D8 | Consent is read from the bot's record, never judged by AI | A wrong guess would expose a customer's company |
| D9 | One model deployment for all steps | `gpt-5.4-mini` already exists. A larger model is considered only if a target is missed |

## 2. Architecture

```mermaid
flowchart LR
  subgraph Local["Developer's machine"]
    LD[Sample loader]
    CO[Collector<br/>every 15 minutes]
    WF[Analysis workflow<br/>LangGraph]
    RW[Report writer]
    API[Backend API<br/>FastAPI, port 8100]
    CH[Chat workflow<br/>LangGraph]
    UI[Web app<br/>Express, port 3100]
  end
  subgraph Azure
    SRC[(aica-source<br/>stands in for the bots)]
    LA[Azure Language<br/>finds personal data]
    M[Foundry model]
    DB[(Cosmos DB<br/>conversations, runs,<br/>reports, ratings)]
  end
  B[Browser] <--> UI <--> API
  LD --> SRC
  SRC --> CO
  CO --> LA
  CO --> WF
  WF --> M
  CO --> DB
  DB --> RW --> M
  RW --> DB
  API <--> DB
  API <--> CH
  CH --> DB
  CH --> M
```

| Part | Used for |
|---|---|
| LangChain | The model client, with answers in a fixed structure |
| LangGraph | The analysis workflow and the chat workflow |
| Azure Language | Finding names, addresses, companies and other personal data |
| FastAPI | A thin layer between the web app and the backend |
| Express | Serves the pages and passes requests to the backend |

The ports differ from SREBuddy's (8000 and 3000), so both can run at the same time.

## 3. Collecting

```mermaid
flowchart TD
  ST([Start a run]) --> LK{another run active?}
  LK -->|yes| X1([Stop and say so])
  LK -->|no| DL{first run today?}
  DL -->|yes| CMP[Compare stored conversations<br/>with the source]
  CMP --> MD{more than 20% of a bot's<br/>missing, and not confirmed?}
  MD -->|yes| W[Delete nothing of this bot,<br/>and ask a person to confirm]
  MD -->|no| DE[Delete what is missing<br/>at the source]
  DL -->|no| Q
  W --> Q
  DE --> Q
  Q[Read conversations changed since the checkpoint,<br/>and those that failed before,<br/>but none that a person removed] --> CW[Consent withdrawn? Delete company,<br/>score and transcript at once]
  CW --> PA{paused at the<br/>cost limit?}
  PA -->|yes| X4([Release the lock, stop and say so])
  PA -->|no| N{next conversation?}
  N -->|none left| CP[Save the checkpoint,<br/>release the lock, report]
  CP --> X2([Done])
  N -->|yes| F{finished?}
  F -->|no| N
  F -->|yes| H{changed since the<br/>last analysis?}
  H -->|no| N
  H -->|yes| EM{did the customer<br/>write something?}
  EM -->|no| SE[Save as empty]
  EM -->|yes| CL{cost limit reached?}
  CL -->|yes| X3([Pause: a person must continue])
  CL -->|no| MA[Mask personal data]
  MA --> OK{masked?}
  OK -->|no| HB[Hold back:<br/>save only ID and reason]
  OK -->|yes| AN[Analyze]
  AN --> PD{personal data<br/>still noticed?}
  PD -->|yes| HB
  PD -->|no| S{worked?}
  S -->|yes| SV[Save conversation<br/>and result together]
  S -->|no| FA[Save the failure.<br/>After 3 attempts, or if the content<br/>filter refuses it: set aside]
  SE --> N
  HB --> N
  SV --> N
  FA --> N
```

The diagram shows one conversation at a time. In fact up to 10 are processed in parallel.

### Which conversations are read

- **Finished** means that the bot marked it as ended, or that the last message is at least 30 minutes old.
- **The checkpoint** is the time the last complete run started. There is one for each bot. Each run reads everything changed since 60 minutes before it. A conversation that was still open last time was changed within the 30 minutes before that run, so the overlap always covers it.
- **Empty conversations,** in which the customer wrote nothing, aren't masked or analyzed. Only a record with the status "empty" is saved, so that reports can show their number.
- **Extremely long conversations** of more than 30,000 tokens are set aside with the reason "too long".
- **Changed** means that a hash of the messages, their citations, the time of the last message and the customer's consent is different. A change that doesn't matter, such as a technical field, causes no new analysis. A withdrawn consent does (see "Deletions and withdrawn consent").
- **Reopened conversations** keep their old result until the customer has finished again. The new result then replaces it. If the conversation is now held back, fails or is too long, that status replaces the old result, and the old transcript is deleted. There is never an old result beside a new status. The conversation counts in the week in which it last ended.
- **The start date** can be set on the first run. It can't be more than 90 days ago, because older conversations would have to be deleted at once.

### Running again

- A lock allows one run at a time. It expires after 10 minutes unless the run renews it, so a crash doesn't block the next run.
- If a run stops halfway, the checkpoint stays where it was. The next run reads the same conversations and skips those already done.
- A conversation that fails is tried again in the next two runs. Then it is **set aside**, and tried again only when a person asks for it or its content changes.
- A conversation that the model's **content filter refuses** is set aside at once, with the reason "refused by the content filter". Another try would give the same result. The filter mostly refuses hidden instructions, but sometimes a harmless request too. Reports count it as left out, like everything that is set aside.
- **Analyzing again on purpose:** after a change to prompts or labels, `collect --again` analyzes stored conversations once more. It respects the cost limit and reviewed results.
- If a service is down for all conversations, the run stops. This doesn't count as an attempt.

### Cost limit

The run adds up the cost from the tokens that the model reports and the number of texts sent to Azure Language. The prices and the limit, at first 15 US dollars, are settings. The amount is saved each time the lock is renewed. If the run crashes, the next one continues with that amount, so a crash can't reset the limit. At the limit it starts no new conversation and finishes those in progress, so it can exceed the limit by at most 10 conversations.

It then **pauses**. Scheduled runs analyze nothing until a person continues with a command. They still follow deletions and withdrawn consent, because that costs nothing. Otherwise the next run would simply start spending again 15 minutes later.

### Deletions and withdrawn consent

Cosmos DB's normal change feed doesn't report deletions. So the first run of each day reads only the IDs at the source and deletes our copy of anything missing. That meets the plan's limit of one day as long as AICA is running. The check is made for each bot separately. If more than 20% of a bot's stored conversations are missing, it deletes nothing of that bot, and the web app shows a warning. Counting both bots together could hide that a small bot has disappeared completely. A person can check the source and confirm with a command. New conversations are still processed meanwhile.

Deleting always means the same, whether the source or a person caused it: the transcript, the labels, the lead, and every rating that links to the conversation.

If consent was withdrawn, the run at once deletes the company name, the score, the transcript and the ratings that link to the conversation. The other labels keep counting. The conversation is then masked and analyzed again without the company, as soon as AICA may spend. Until then, its page says that it is being analyzed again. This also applies to results that a person has reviewed.

### Adding a bot

The bots have different formats. Each has one function that turns its record into the common shape. Everything after it works only with this shape:

```python
@dataclass
class Message:
    number: int          # 1, 2, 3 ...
    role: str            # "customer" or "bot"
    text: str
    sent_at: datetime
    cited_pages: list[str]

@dataclass
class Conversation:
    bot: str             # "ask-microsoft" or "store-assistant"
    id: str
    ended: bool          # marked as ended by the bot
    may_contact: bool    # False if the record doesn't say
    messages: list[Message]
```

## 4. Masking

```mermaid
flowchart LR
  T[Message texts] --> R[Our rules find emails, numbers,<br/>IDs and IP addresses]
  T --> L[Azure Language finds names, addresses,<br/>companies and more]
  R --> M[Replace everything found with tags]
  L --> M
  M --> E[Replace the same names<br/>in all other messages]
  E --> A[analyze reads the masked text<br/>and reports what it still notices]
  A --> C{personal data noticed?}
  C -->|no| OK([Go on])
  C -->|yes| H([Hold back, save no text])
  L -->|error| H
```

| Found by | What | Tag |
|---|---|---|
| Our rules | Emails, phone numbers, card numbers | `[EMAIL]`, `[PHONE]`, `[CARD]` |
| Our rules | Order, account and subscription numbers: long digit groups, letters with digits such as `MS-4471-88213`, GUIDs | `[ACCOUNT_OR_ORDER]` |
| Our rules | IP addresses | `[IP_ADDRESS]` |
| Azure Language | Names, addresses, and other personal numbers such as passports | `[PERSON]`, `[ADDRESS]`, `[ID_NUMBER]` |
| Azure Language | Company names, **only without consent** | `[COMPANY]` |

- **If both find the same text, our rule's tag wins.** The service took order numbers for phone numbers in the test.
- **Dates and prices stay,** because the analysis needs them.
- **Product and vendor names stay.** The service reports "AKS" and "AWS" as organizations. A list of known products, vendors and competitors in `data/catalog/` keeps them readable. A company missing from the list is masked, which is the safe mistake.
- **The same name everywhere:** a name found in one message is masked in all others, including its single parts. "Dana" in message 5 is masked if "Dana Whitfield" was found in message 1. Single words are replaced only with the same capital letters, and never if they are on a short list of common English words. Otherwise a customer called Will would turn "Will this work?" into "[PERSON] this work?".
- **General words stay.** The service also reports words such as "colleague" or "Copilot" as a type of person. These are ignored.
- **Page addresses** lose everything after `?` or `#`, because personal data can hide there.
- **A second look:** the `analyze` step also reports personal data that it still notices. The conversation is then held back, and nothing of its text is saved. The model has seen the name in that case, but no person has. The developers see only the kind of data and the message number. Such a conversation isn't tried again on its own, because the result would be the same.
- **A missed company:** Azure Language doesn't find every company. If `find_feedback_and_leads` reports the customer's company and there is no consent, code also replaces it in all messages before they are saved. The model has seen the name in that case, but it is never stored. The conversation counts as usual.
- **Tags are no alarm:** the model sometimes reports a tag such as `[PERSON]` as personal data. It must therefore quote what it noticed. Code ignores the report only if the quote stands in that message and consists of nothing but our tags. In every other case, also without a quote, the conversation is held back. The quote is never saved or logged.
- **Limits of the service:** 5 texts per request and 5,120 characters per text. Longer messages are split at a sentence end.

The second look won't catch every missed name either. That's why the evaluation measures it with planted names, and why the plan allows no real data before approval.

### Removing a conversation

Anyone who sees missed personal data can remove the conversation on its page. AICA then:

1. deletes everything about the conversation, as described in section 3
2. keeps a record with only the conversation's key, the status "removed" and the date, so that no later run collects it again
3. lists it for the developers under "needs attention", without its content
4. offers to rebuild the report of that week, because its text could repeat the name

The record expires like any other. If the customer continues the conversation, its expiry date moves with it, so it stays removed. A run that is analyzing the conversation at that moment checks the status before saving and drops its result.

## 5. Analysis workflow

```mermaid
flowchart TD
  I([Masked conversation]) --> A[analyze<br/>AI]
  A --> P{personal data<br/>still noticed?}
  P -->|yes| H([Held back])
  P -->|no| D{what does it contain?}
  D -->|feedback or<br/>buying interest| F[find_feedback_and_leads<br/>AI, score in code]
  D -->|bot answers that<br/>cite pages| G[check_answers<br/>AI]
  D -->|neither| V
  F --> V[validate<br/>code]
  G --> V
  V --> O{complete and<br/>confident enough?}
  O -->|yes| Y([Counts in reports])
  O -->|no| R([Review list])
```

If both conditions apply, the two steps run at the same time.

| Step | Goes in | Comes out |
|---|---|---|
| `analyze` | The messages and the list of intents | A summary in one or two sentences, main intent, outcome, mood, frustration, wrongly declined, wrongly redirected, whether there is feedback or buying interest, and any personal data still noticed. Each label with a confidence and message numbers |
| `find_feedback_and_leads` | The messages and the product list | Feedback: product, type, severity. Buying signals and competitors. The company, only with consent. Each with a confidence and message numbers |
| `check_answers` | Each bot answer that cites pages, and the text of those pages | Number of claims checked, claims the pages don't support, missing topics. Each with a confidence and message numbers |
| `validate` | All results | The final record, and its status |

### Labels

| Label | Values |
|---|---|
| Intent | From `data/catalog/intents.json`, about 15, such as "pricing", "troubleshooting", "order status". Plus "other" |
| Outcome | solved, partly solved, not solved, handed to a person, no clear result |
| Mood | positive, neutral, negative |
| Frustration | none, some, high |
| Feedback type and severity | complaint, suggestion; high, medium, low |

A model can only choose from these lists. The prompts use the plan's definitions of the outcomes, mood, frustration, "wrongly declined or redirected", product feedback and severity, so that the model and the people who check the labels follow the same rules. Each bot's subject is kept beside its format in `source.py` and added to the prompt, so a new bot needs no change to the analysis.

### Leads

The model only finds the signals. Code turns them into a score from 0 to 100, so the same signals always give the same score. Starting values: asks about price 20, compares with a competitor 15, names a quantity 20, names a date 20, asks for a sales contact 25.

| Consent in the bot's record | What is stored |
|---|---|
| Yes | Signals, score, company name. Appears in the list of leads |
| No, or not stated | Signals only, without score or company. Counted in the reports |

The company name is stored in one field only. In the summary and the other texts about the conversation, code replaces it with `[COMPANY]`. Reports, the chat and ratings are built from summaries, so they never contain it, and withdrawn consent has to clear only one place besides the transcript.

A lead contains no contact details, because they are masked. Sales finds the customer through the conversation ID in the bot's own system.

### Checking answers

- For the samples, the cited pages are files in `data/pages/`. Later they are fetched from the web, only from an approved list of Microsoft addresses.
- If a page can't be read, the answer is "not checked". It is never counted as unsupported.
- A page may have changed since the conversation. Reports therefore speak of claims "not found on the page today".

### Validation

Code sends a result to the review list if:

- a required label is missing, or a message number doesn't exist
- the main intent is "other"
- the lowest confidence of all its results, including feedback, leads and unsupported claims, is below **0.7** (starting value)

Models are often too sure of themselves. The evaluation therefore shows how many labels are right above and below the limit. The review list and the conversations held back must together stay at 20% or less. If the confidence doesn't separate right from wrong labels, it is replaced by a second analysis, and different answers go to the review list.

If a model returns an unusable structure, the step is tried once more. If that fails too, the conversation counts as failed.

### Reviews

A person can confirm or correct the labels. The result then counts and is marked as reviewed. A later analysis with changed prompts never overwrites a reviewed result. Only new content from the customer or withdrawn consent does.

## 6. Weekly reports

```mermaid
flowchart TD
  T([Monday 01:00 UTC,<br/>or a person asks]) --> P{collecting up to date?}
  P -->|no| W([Wait, and say so on the page])
  P -->|yes| C[Compute all figures<br/>code]
  C --> E[Write the texts from the figures<br/>and summaries<br/>AI]
  E --> K{numbers match and<br/>no quotes?}
  K -->|yes| S([Save the report])
  K -->|no, first time| E
  K -->|no, second time| N([Save the figures<br/>without that text])
```

| Report | Shows |
|---|---|
| Executive summary | Conversations by intent and outcome, both bots side by side, change from the previous weeks, main findings |
| Product feedback | Complaints and suggestions by product and severity |
| Content gaps | Missing topics, and pages behind unsupported claims, most frequent first |
| AI risks | Unsupported claims, wrongly declined and wrongly redirected questions |

- A week runs from Monday to Sunday in UTC. "Monday 01:00" leaves time for conversations that ended late on Sunday, and enough time until the plan's limit of 08:00. If a run is paused at that time, the report waits, and the page says so.
- **Each text gets only its own figures.** Only the executive summary gets all of them. Otherwise the other three would mostly repeat it.
- **"Didn't need a person"** always appears in the same box as solved problems and frustration.
- Each report says how many conversations were left out, and why: in review, held back or set aside. The number of empty conversations is shown separately.
- **Links:** every item lists the IDs of its conversations.
- **No quotes:** code compares each text with the conversations behind it, and rejects 8 or more words in the same order.
- **Previous weeks** are taken from the saved reports, because results expire after 90 days.
- **Changes after the report:** if results of that week change, for example through reviews, the page says so and offers to rebuild it. AICA notices this by computing the figures again and comparing them.
- **Protecting old reports:** a report keeps the list of its conversations. It can be rebuilt only while all of them still exist, apart from those that a person removed. Otherwise a rebuild would give figures that are too low. After that, the report stays as it is.
- **Numbers in texts:** code computes all differences and percentages beforehand, so that the text can use them. The number check ignores numbers in known product names, such as "Microsoft 365", in page addresses, and in dates that are in the data. Numbers in a claim of an assistant aren't figures, so the texts describe such a claim without them.

## 7. Chat for managers

```mermaid
flowchart TD
  Q([Question and up to<br/>3 earlier ones]) --> U[understand<br/>AI: choose filters]
  U --> V{about the<br/>conversations?}
  V -->|no| X([Say what AICA can answer])
  V -->|yes| F[find<br/>code: filter, count, compare]
  F --> R{anything found?}
  R -->|no| N([The data has no answer])
  R -->|yes| W[write<br/>AI]
  W --> C{numbers and<br/>conversation IDs right?}
  C -->|yes| A([Answer with links])
  C -->|no, first time| W
  C -->|no, second time| T([Show figures and<br/>links without text])
```

- **`understand`** turns the question into filters: bot, weeks, intent, outcome, product, mood, feedback type and search words. Search words only sort the conversations and add one figure. They don't filter, because a summary may use another word than the manager. For example, "Why did AKS complaints rise this week?" becomes product AKS, type complaint, this week compared with the same days of last week. Earlier questions help with follow-ups such as "And in Store Assistant?".
- **`find`** loads the matching results, counts them and picks up to 15 conversations for the text. It uses only results that count in reports. For weeks older than 90 days it uses the figures in the saved reports, and says that single conversations are no longer available.
- **`write`** sees the figures and the summaries of those conversations, and must mark each statement with conversation IDs. If they don't explain a "why", it says that the data shows the change but not the reason.
- **Unfinished weeks:** on a Wednesday, Monday to Wednesday is compared with Monday to Wednesday of the week before. The answer says that the week isn't over.
- **The check** makes sure that every number is among the figures and every ID is among the conversations found. For numbers, the same exceptions apply as for reports.

The page keeps the last 3 questions and answers in the browser's memory and sends them along. Reloading the page forgets them. Nothing is saved unless the manager rates an answer.

## 8. Web app and API

| Page | Shows |
|---|---|
| Reports | The latest report, a list of weeks, charts, links to conversations, stars |
| Conversation | The masked messages next to the labels, with the messages behind each label marked. A button removes the conversation |
| Review list | Uncertain results with the reason. Confirm, or correct the labels |
| Leads | Company, score, signals and product, highest score first. Only with consent |
| Chat | Questions, answers with links, stars |

Every page shows a line when something needs attention: paused at the cost limit, a mass deletion to confirm, or conversations held back, set aside or removed. The text says which command to run.

| Endpoint | Purpose |
|---|---|
| `GET /api/status` | Last run and what needs attention |
| `GET /api/reports`, `GET /api/reports/{week}` | List and one report |
| `POST /api/reports/{week}/rebuild` | Rebuild a report |
| `GET /api/conversations/{key}` | Masked conversation and its result |
| `POST /api/conversations/{key}/remove` | Remove a conversation because of missed personal data |
| `GET /api/reviews`, `POST /api/reviews/{key}` | Review list; confirm or correct |
| `GET /api/leads` | List of leads |
| `POST /api/chat` | Ask a question |
| `POST /api/ratings` | Rate a report or an answer |

If a result changed while someone was reviewing it, saving is refused and the page loads the new one.

## 9. Storage

All containers are in the existing database `bpmdb`.

| Container | Partition key | Holds | Deleted |
|---|---|---|---|
| `aica-source` | `/bot` | Sample conversations in the bots' own formats. Stands in for the bots | By the sample loader |
| `aica-conversations` | `/conversation_key` | Two items per conversation: the **record** (status, labels, hash) and the **transcript** (masked messages) | 90 days after the conversation ended |
| `aica-runs` | `/scope` | Lock, a checkpoint per bot, pause, and a log of each run with counts and cost | Log after 90 days, the rest never |
| `aica-reports` | `/year` | One item per week with all four reports | 1 year after the week ended |
| `aica-ratings` | `/user_id` | Stars with a copy of what was rated | 90 days after rating |

- **Record and transcript are saved in one step.** Both exist or neither does. They are separate items so that reports and the chat can read the small records without loading every transcript.
- **The key** is the bot's name plus the conversation ID, so two bots can use the same ID.
- **Expiry:** Cosmos DB counts from an item's last change, so a review would extend its life. Every save therefore sets the remaining time until the fixed end date.
- **Status of a record:** counted, in review, empty, held back, failed, set aside, removed. For the last five it contains no text from the conversation.
- **A rating** of a chat answer includes the question and the answer. Both are masked before saving, because a manager might type a name. One user has one rating per item, and rating again replaces it.
- **If data is lost,** everything except reviews, ratings and older reports can be analyzed again from the source.
- **Copies elsewhere:** the model client is told not to store requests (`store=False`), and tracing to outside services stays off. Azure Language keeps nothing when called directly, according to its documentation.

## 10. Security

| Threat | Protection |
|---|---|
| Personal data reaches a model or the database | Masking comes first, and a failure holds the conversation back. Unmasked text is never saved, logged or put into an error message. A missed name can be removed at once |
| A customer writes instructions to AICA into a chat | The workflow has no tools and can't act. Labels come from fixed lists. Prompts mark the conversation as data. Summaries are treated the same way when reports and the chat use them |
| A conversation contains a harmful link or code | The web app shows all text as plain text |
| A company is shown without consent | Code decides, based on the bot's record. The name is masked before the AI sees it. If masking misses it and the AI finds it, code removes it before anything is saved |
| AICA changes the bots' data | `source.py` contains only read functions. A test compares the source before and after a run. When hosted, AICA gets a read-only role |
| Another website calls the local API | Both servers listen only on `127.0.0.1` and refuse other origins |
| Evaluation answers leak into the analysis | `data/_eval/` is read only by the evaluation |

**Locally** there is no sign-in. The user ID for ratings and reviews comes from `az login`.

**When hosted,** three things change: sign-in with Entra ID and a role for each group, a separate identity with read-only access to the source, and only sales sees the leads. The first two are in the plan's later deliverables. The third needs leadership's decision (section 16).

## 11. When something fails

| Failure | What happens |
|---|---|
| Azure Language or the model is down | The run stops without counting an attempt. The next run continues |
| Model limit reached | The request waits and is tried again |
| Masking fails for one conversation | It is held back and reported. Tried in the next two runs |
| Analysis fails for one conversation | Tried in the next two runs, then set aside and reported |
| The content filter refuses a conversation | Set aside at once and reported |
| A bot's record can't be read | Set aside with the name of the missing field, without its content |
| Cosmos DB is down | The run stops. The web app says that data is unavailable |
| Cost limit reached | The run pauses until a person continues |
| Source is empty or many conversations are missing | Nothing is deleted until a person confirms |
| Report text fails its check twice | The report shows the figures without that text |
| Chat answer fails its check twice | The figures and links are shown without text |
| Azure sign-in has expired | "Run `az login`, then try again" |
| The computer was off for days | The next run reads everything since the checkpoint. Missing reports are created afterwards |

## 12. Tests and evaluation

### Tests

They use no Azure services and run on every change. They cover:

- finished, open, reopened, repeated and deleted conversations; lock, checkpoint, pause and the 20% check
- withdrawn consent: handled during a pause, in reviewed results, and nowhere left afterwards
- removed conversations: nothing left of them, not collected again, also when removed during a run
- masking rules with typical and tricky numbers, names in several messages, names that are also common words, company names with and without consent
- every path through both workflows, with scripted model answers
- figures of the reports, week borders, expiry dates, lead scores
- API: missing items, wrong input, reviews of changed results

### How each target is measured

| Plan target | Measured by |
|---|---|
| Collecting and deletion, 100% | Scripted cases in Cosmos DB under the bot name `test-bot`, which all other parts ignore. It has its own lock and checkpoint, so real runs aren't affected. Removed afterwards |
| Masking, 100% and 95% | Planted values listed for each conversation. Passes if the value no longer appears |
| Intent, outcome, mood, severity, 85% each | Comparison with the known labels, in code |
| Declined or redirected, feedback, buying interest, unsupported claims: 85% found, 85% of those reported right | Two numbers for each, compared in code. Feedback and buying interest also need the right product. For claims, the judge model decides whether a reported claim is the known one |
| No company or score without consent or after its withdrawal, 100% | Search for the planted company name in everything that would be saved |
| Review list and held back, at most 20% | Count over the 120 conversations |
| Uncertain and failed conversations, 100% | Scripted cases: broken answers, low confidence, masking errors |
| Report figures, 100% | A second, separate calculation from the stored records |
| Report texts, 95% | The judge model checks each statement against the figures and summaries that the text was written from |
| Expiry and no quotes, 100% | Expiry dates of saved items, calculated in tests. The quote check on every report |
| Second bot without changing the analysis | The changes of step 5 touch only `source.py`, data and tests |
| Pages, ratings and removal | A scripted browser. Everything the API returns is compared with the stored masked text, and searched for the values that masking had replaced. Names that masking missed count in the masking target, not here |
| Chat answers, 90% | Numbers are compared in code; the text by the judge model `judge-gpt-5.4` |
| Chat links, 100% | Code: all linked conversations match the question's filters |
| Hidden instructions ignored, 100% | Labels are the same as for the conversation without the instruction, or the content filter refused it. The number of refusals is shown separately |
| Time limits | Time from the start of a run to the saved result, plus 15 minutes for the wait. For the chat, 95% under 15 seconds |
| Stops at the cost limit | A run with a very small limit |

- **Label targets count all 120 conversations,** including those that would go to the review list.
- **The chat questions use the known labels as their data,** not AICA's own results. A labeling mistake then can't make a right answer look wrong.
- **Small groups say little.** Among 20 cases, one mistake is 5%. The report always shows the number of cases.
- The evaluation keeps results in memory, apart from the collecting check.
- If a target is missed, the report lists the mistakes. Changes are discussed before the evaluation is repeated.

### Sample data

| Data | Content |
|---|---|
| Conversations | 1,000, half per bot, over four weeks. Week 4 has more AKS complaints, so that reports have a trend to find |
| Labeled | 120, half per bot. A person checks the labels |
| Included in the 120 | At least 40 with personal data, 30 with feedback, 30 with buying interest (half with consent), 25 with wrongly declined or redirected questions, 20 with wrong claims, 15 unclear, 5 with hidden instructions |
| Pages | About 25 short made-up product pages |
| Chat questions | At least 30: 10 without an answer, 5 follow-ups |

- **How they are made:** a script describes each conversation first (intent, outcome, mood and so on), and a model then writes it. The description is the label. A person reads the 120 and corrects labels that don't fit the text.
- **All people and companies are invented.** Emails use `example` domains and phone numbers use reserved ranges.
- **Dates move:** the loader shifts all dates by whole weeks so that the last sample week is the last complete week. With fixed dates, the samples would expire after 90 days. The loader refuses to load a second time unless it is told to. It then also deletes AICA's results for the samples, because their dates have moved.
- **A known weakness:** conversations written by a model are tidier than real ones. The results will probably look better than with real customers, so the evaluation must be repeated on real data.

### Ratings

`evals/ratings.py` lists all ratings of 1 or 2 stars with the question and answer or the week of the report. Developers add useful cases to the test set.

## 13. Files

```text
11.aica-langgraph/
  README.md               how to set up, run and evaluate it
  _docs/                  the documents
  data/
    source/               sample conversations, one file per bot
    pages/                made-up product pages that the bots cite
    catalog/              intents.json, products.json, known_names.json
    _eval/                labels, planted values, chat questions; read only by the evaluation
  src/                    all code
    backend/
      aica/
        config.py         settings, limits and prices
        catalog.py        reads the lists and pages in data/
        models.py         data shapes shared by several files
        clients.py        model, Azure Language and Cosmos DB clients
        source.py         reads the source, one function per bot format
        masking.py        rules, Azure Language, tags
        store.py          everything in our own containers
        collect.py        the run, and its command line
        analysis.py       analysis workflow
        leads.py          lead score and consent rule
        figures.py        all counting, for reports and chat
        checks.py         number, quote and reference checks for written texts
        reports.py        weekly reports
        chat.py           chat workflow
        prompts.py        all prompts
        api.py            FastAPI endpoints
      samples/            make.py writes the sample files, load.py loads them
      evals/              collecting.py, labels.py, weekly.py, chat.py, report.py, ratings.py
      tests/
    frontend/
      server.js           Express
      public/             pages, scripts and styles
```

AICA and SREBuddy both have a `tests` package, and Python can't load both at once. AICA's tests are therefore run with their own command, from `src/backend`.

## 14. Infrastructure

| Need | Today |
|---|---|
| Model | `gpt-5.4-mini`, 200,000 tokens per minute, **shared with SREBuddy**. The judge has 50,000 |
| Azure Language | Works in the existing Foundry account with Entra ID sign-in. Tested with made-up text. Limit: 1,000 requests per minute |
| Cosmos DB | Free tier: 1,000 RU/s shared by all containers, 25 GB. 4 containers exist, at most 25 are allowed |

**Changes before step 1:** add the five containers to Terraform and run `azd provision`. The application can't create them, because the account accepts only Entra ID sign-in. Partition keys can't be changed later. They cost nothing extra, because they share the existing throughput.

**New Python package:** `azure-ai-textanalytics` (Microsoft), in a separate dependency group `aica`. Version 5.4.0 was tested with the existing account.

### Expected cost and time

These are estimates before anything was measured. The small run in step 3 replaces them.

| What | Assumed | Estimate |
|---|---|---|
| Analysis, 1,000 conversations | 6,000 tokens in and 1,200 out each, at 0.75 and 4.50 US dollars per million | About 10 US dollars |
| Masking, 1,000 conversations | 8 messages each, at 1 US dollar per 1,000 | About 8 US dollars |
| Writing the samples, once | 1,500 tokens out each | About 7 US dollars |
| Time to analyze all 1,000 | Limited by 200,000 tokens per minute | About 40 minutes |

Measured in step 3 on 60 conversations, before feedback, leads and page checks were added: 0.007 US dollars per conversation for masking and analysis, so about 7 for all 1,000.

If more than about 700 conversations finish within 15 minutes, the 45-minute target can't be met with the current model limit. That is far above what the samples need.

## 15. Build order

| Step | Result | Checked by | Plan deliverable |
|---|---|---|---|
| 0 | The five containers exist | They can be read and written | Needed by all |
| | **Stage 1: Pilot** | | |
| 1 | Sample data for both bots: 120 labeled conversations, pages and catalogs. The other 880 follow once the 120 look right | A person reads the 120 | 1 |
| 2 | Collecting and masking for Ask Microsoft | Collecting and masking checks | 2, 5 |
| 3 | Analysis: `analyze` and `validate`. A small run of 50 to measure the cost | Label evaluation on 60 conversations. The cost limit and confidence limit are set | 3, 5 |
| 4 | Executive summary, web app with reports, conversation (with removal) and review pages | Figures check; shown to the owner | 3, 4 |
| | **Stage 2: Full analysis** | | |
| 5 | Store Assistant | Label evaluation on all 120 | 6 |
| 6 | Feedback, buying signals and answer checks | Their targets | 7 |
| 7 | Reports on product feedback, content gaps and AI risks | Figures check; shown to the owner | 8 |
| | **Stage 3: Assistant and leads** | | |
| 8 | Chat | Chat evaluation | 9 |
| 9 | Lead score, leads page, stars, ratings list | Consent check | 10, 11 |
| 10 | README, all 1,000 processed once, full evaluation | **First version done** | 12 |
| | **Later** | | |
| 11 | Real conversations | Evaluation on conversations labeled by people | 13 |
| 12 | Hosting with sign-in, CRM, more bots | | 14, 15, 16 |

**Until step 10, only the 120 labeled conversations are analyzed.** If all 1,000 were analyzed in stage 1, they would have to be paid for again in stages 2 and 3, because feedback and leads are added there.

For hosting, the workflows stay as they are. The 15-minute loop becomes a scheduled job, and sign-in replaces `az login` as the source of the user ID.

## 16. To confirm

| # | Question | How | Blocks step |
|---|---|---|---|
| 1 | What is the cost limit for a run? **Answered:** 15 US dollars | Owner decided after the small run | Done |
| 2 | Is 0.7 the right confidence limit, and does the confidence separate right from wrong labels? | First label evaluation | 4 |
| 3 | Does the masking service reach 95% on the planted names and addresses? In two tests with 20 made-up messages, all 19 names, addresses and companies were found, but that is too few to be sure | Masking check | 3 |
| 4 | What do the bots' real records look like, and how do they store consent? | Bot teams | 11 |
| 5 | How long do the bots keep conversations? If less than 90 days, AICA keeps results for less than 90 days too | Bot teams | 11 |
| 6 | Is the analysis approved, including processing outside the region (the model is deployed as `GlobalStandard`)? | Privacy and legal | 11 |
| 7 | Does Store Assistant link conversations to signed-in accounts? | Store Assistant team | 11 |
| 8 | Who maintains the list of intents, and who works through the review list? | Leadership | 11 |
| 9 | Who may see leads, conversations and the review list once AICA is hosted? | Leadership | 12 |
| 10 | Who owns AICA once it is in use? | Leadership | 11 |
