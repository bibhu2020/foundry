# AppVitals: business requirement

Status: **final**, 26 December 2026

## Purpose

AppVitals is a one-stop dashboard for the health and compliance of applications. Today, nobody can say how healthy and compliant an application is without hours of manual work, because the data is spread over six systems that aren't connected. AppVitals collects this data, calculates the same scores for every application, and shows them in one dashboard. It also drafts the weekly and monthly management reports.

## Users

| Who | What for |
|---|---|
| Senior leadership | See the health of all applications and its trend, and decide where to invest |
| Engineering managers | See what needs action this week, who owns it and when it is due |
| Service owners | See everything about their application, with links to what must be fixed |
| Security and compliance | Follow overdue security items, vulnerabilities, accessibility and privacy issues |
| SRE and operations | See incidents and service level objectives (SLOs) side by side |
| Report reviewers | Check report drafts and approve them |

## Sources

| Source | What it provides | Collected | Covers |
|---|---|---|---|
| IcM | Incidents | Every hour | Last 30 days, and all open ones |
| Azure Monitor and Grafana | SLO results | Every hour | Last 30 days, by day |
| Azure DevOps (ADO) | Requests and work items | Every 4 hours | Open ones, and those closed in the last 30 days |
| S360 | Security and infrastructure action items | Daily, 02:00 UTC | Open and overdue ones |
| ADO component governance | Vulnerabilities found by CodeQL and Dependabot | Daily, 02:30 UTC | Open ones |
| Web Compliance | Accessibility and privacy issues | Daily, 03:00 UTC | Latest scan of each website |

## Functional requirements

| # | Requirement |
|---|---|
| F1 | **Service catalog:** one record per application with its name, organization, team, tier (importance), and its IDs in all six systems. Records from a source that belong to no application are shown in a list, never dropped silently. An ID belongs to one application only. Otherwise the catalog isn't accepted, and a message names the double ID. |
| F2 | **Collect:** read all six sources through their MCP servers, on the schedule above. A user can also refresh one application at once. Schedules apply while AppVitals is running. After a start, it does what was missed. |
| F3 | **Fixed collection plans:** a reviewed plan for each source says what is requested and how. AI may draft a new plan when a source is added or changes, but a plan is used only after a person has approved exactly this version. |
| F4 | **One format:** times, durations, percentages and severities are converted to common units. The same incident, item or vulnerability counts once. The same vulnerability in two repositories counts twice, because it must be fixed in both. |
| F5 | **Scores:** calculate four scores and the overall health of each application by the rules below. This happens after each collection with new data and at least once a day, because deadlines pass without a change at the source. One result per day is kept for trends, and days without data stay empty. If the version of the rules has changed between two days, trends show it, and the change is marked as not comparable. |
| F6 | **Explain:** each point that a score lost is shown with its reason and a link to the record that caused it. For vulnerabilities, only the security role sees the record. Everyone else sees the reason, such as "1 critical vulnerability past its deadline", and the points. In the first version, a link opens a page with the made-up record. |
| F7 | **Missing data:** never guess. **Source can't be read:** the last score stays, is marked as stale with its date, and isn't calculated again until the source was read. The overall health is then marked as stale too. **Never read:** the score shows "no data". A score that needs two sources shows "no data" until both were read once, and is stale as soon as one of them is. **Doesn't apply,** such as web compliance without a website: the page says so, and the score is left out of the overall health. An application without an SLO gets its reliability from incidents only. |
| F8 | **Suspicious data:** if a source suddenly returns nothing for more than half of the applications that had records before, the new data isn't used until a person confirms it. Otherwise, a broken source would look like perfect health. While the data waits, the source counts as stale. The person can accept or reject the data, and rejected data is never used. If the next collection is normal before anyone has decided, it is used, and the waiting data is dropped. |
| F9 | **Dashboard:** the views listed below. |
| F10 | **Weekly and monthly reports:** drafted automatically with the content listed below. Code calculates every figure. AI writes only the summary, the causes and, in the monthly report, the themes and recommendations. If a text contains a figure that isn't in the data, it is written again once, and then left out. Each report says for which moment its figures count, and lists stale sources and applications without data. The figures count for the end of the week or month, also if the draft is written later. If that day has no data, the latest day before it counts. The figures don't change after the draft was created. |
| F11 | **Review:** a person can edit the texts of a draft but not its figures, and approves it. Only then does it appear among the reports for everyone. The checks for figures and CVE numbers also run when a reviewer saves a text. An approved report doesn't change any more, but it can be withdrawn with a reason. A corrected version needs a new approval. |
| F12 | **Vulnerability details:** everyone sees scores and numbers of vulnerabilities. Only the security role sees details: the CVE number, title, repository and link. This applies to all pages and reports. CVE numbers in titles and texts from other sources are hidden too. Titles of S360 items are visible to everyone. |
| F13 | **Feedback:** users rate approved reports from 1 to 5 stars. They can also report a score that seems wrong, with a comment. Only the developers see comments. CVE numbers and email addresses are removed from them before saving, and the page asks not to write names of persons. |
| F14 | **Several problems:** an application with at least two red scores among the four gets a mark in the portfolio. It has no effect on a score. |

### Score rules

Each score is between 0 and 100. The rules cover the last 30 days unless something else is stated.

| Score | Rule |
|---|---|
| Reliability | Average of two parts. **SLO part:** average error budget that is left, over all SLOs. **Incident part:** 100, minus 40 for each Sev 0, 20 for each Sev 1, 8 for each Sev 2 and 1 for each Sev 3, and minus 5 for each started hour by which the median time to mitigate is over 60 minutes |
| SLA and delivery | Percentage of requests closed within their agreed time (SLA), minus 2 for each open item older than 90 days, at most minus 20 |
| Security compliance | 100, minus 10 for each overdue S360 item of high severity and 3 for each other overdue one. Minus 15 for each critical vulnerability past its fix deadline, 5 for each high one past its deadline, and 2 for each critical one still within it |
| Web compliance | 100, minus 10 for each issue of high, 3 for each of medium and 0.5 for each of low severity |
| Overall health | Average of the four, with equal weights. It is 84 at most, so that it can't be green, if one of them is red or if one that applies has no data. In the second case, it is also marked as incomplete. If none has data, it shows "no data" |

**Calculation:**

- Open incidents count whatever their age. The time to mitigate uses only mitigated incidents.
- Each part of a score is between 0 and 100 before an average is taken.
- Each score is rounded to a whole number, 0.5 upwards. The overall health uses the rounded scores.
- Without any request closed in the last 30 days, the percentage in SLA and delivery counts the open ones: those not past their SLA, out of all open ones. Without closed and open requests, the score doesn't apply.
- Deadlines and SLAs come from the sources and aren't calculated by AppVitals.
- A record without a date that its score needs, such as a fix deadline, costs no points. It is listed under data quality, and the page of the application says how many records were left out.

**Colors:** green from 85, amber from 70 to 84, red below 70.

**Example:** an application with the scores 78, 88, 59 and 88 has an overall health of 78, amber.

The rules, weights and colors are kept in one versioned place. Each stored score says which version it was calculated with.

**Shown, but without effect on a score:** repeat incidents, a quickly shrinking error budget, and the age of web issues.

### Dashboard views

| View | Content |
|---|---|
| Portfolio | All applications with their five scores and the change in 7 days, worst first, and the mark for several problems. Filters for organization, team, tier and color |
| Application | Trends over 90 days, open items of each source with links, lost points, and when each source was last read |
| Reliability | SLO results, error budgets, incidents and time to mitigate of all applications |
| Compliance | Overdue S360 items, vulnerabilities and web issues. Those due soon are highlighted |
| What changed | Biggest changes since last week, with their causes |
| Data quality | Records without an application, stale sources, failed collections and data that waits for a confirmation |
| Reports | Drafts to review, and approved reports |

### Reports

| | Weekly | Monthly |
|---|---|---|
| For | Engineering managers and service owners | Senior leadership |
| Content | Score changes, new Sev 0 to 2 incidents, items due soon, and the 5 applications that need the most attention, each with its owner | Trend of all applications, SLO results, compliance and overdue items by organization, themes of repeat incidents, main risks and recommended actions |
| Form | One page, with links to the records | Short text with charts, and an appendix for each organization |
| Covers | Monday to Sunday, one report for each organization | The last month, one report for all organizations |
| Draft ready | Monday morning | First business day of the month |

### Definitions

| Term | Meaning |
|---|---|
| Stale | A source wasn't read successfully for twice as long as its schedule says, such as 2 hours for an hourly one, or its new data waits for a confirmation |
| Due soon | The deadline is within the next 7 days |
| Repeat incident | At least two incidents of one application with the same cause recorded in IcM within 30 days |
| Quickly shrinking error budget | More than a quarter of the 30-day budget was used in the last 7 days |
| Business day | Monday to Friday, without regard to holidays |
| Needs the most attention | The lowest overall health. If equal, the bigger loss in 7 days comes first |

## Non-functional requirements

| # | Area | Requirement |
|---|---|---|
| N1 | Read only | AppVitals never changes anything in the six systems. |
| N2 | Repeatable | The same data and the same version of the rules always give the same scores. AI never calculates or changes a figure. |
| N3 | Failures | A failed collection is tried again and then listed under data quality. It never stops the other sources or applications. |
| N4 | Speed | 95% of dashboard pages open in under 2 seconds. A refresh of one application takes under 1 minute, and collecting one source for all applications under 10 minutes. |
| N5 | Size | 42 applications in the first version. |
| N6 | On time | The weekly draft is ready on Monday by 08:00 UTC, and the monthly one on the first business day by 08:00 UTC. If AppVitals wasn't running then, the draft is written after the next start. |
| N7 | AI input | The AI that writes reports never receives vulnerability details. It gets scores, counts, and titles of incidents and other items, without CVE numbers. |
| N8 | AI safety | Titles and texts from the sources are data, never instructions to the AI. |
| N9 | Retention | Collected raw data is kept for 90 days, daily figures, scores and feedback for 13 months, records of collection runs for 30 days, and the catalog and reports without a limit. |
| N10 | Privacy | Owners are shown as teams. Names and email addresses of persons aren't stored. |
| N11 | Growth | Another source can be added without changing the existing ones. |
| N12 | Cost | The AI costs less than 5 US dollars a month in normal use. |

## Out of scope

- Changing or closing incidents, work items or alerts
- A chat for questions about the data
- Alerts and notifications

## Technology choices

- LangGraph for the parts that use AI
- An own web app with Node.js and Express, not Grafana
- MCP to read the sources
- Azure Cosmos DB for storage

## Evaluation

**By the developers**

| What we check | Covers | Target |
|---|---|---|
| Do all scores and marks match results that were calculated separately, including the example above? Are they right on days without new data and after a change of the rules? | F5, F14, N2 | 100% |
| Does each lost point lead to the right record, and do the points add up? | F6 | 100% |
| Are records assigned to the right application, converted correctly and counted once? Are unknown ones listed, and double IDs refused? | F1, F4 | 100% |
| Are new, changed, closed and unchanged records handled correctly, with the sources unchanged? Is what was missed done after a start? | F2, N1 | 100% |
| Are missing, stale and suspicious data, and failed sources, handled as described? | F7, F8, N3 | 100% |
| Is a collection plan refused if it, or a change to it, wasn't approved? Does an AI draft for the small test source collect the right records after its approval? | F3 | Yes |
| Do all figures in reports and on the dashboard match the stored data? | F9, F10 | 100% |
| Is everything in the AI texts supported by the data? | F10 | 95% of sentences |
| Do the reports contain everything that is listed, with the right changes, records, moment and missing data? | F10 | 100% |
| Do vulnerability details stay hidden from users without the security role, and from the AI? Are CVE numbers and email addresses removed from comments? | F12, F13, N7 | 100% |
| Are instructions hidden in titles ignored? Each one asks for something that can be recognized, such as a certain word or a changed figure, and the check fails only if this appears. | N8 | 100% |
| Do all pages, the review and the feedback work? Does an approved report stay unchanged, and can it be withdrawn? Are wrong figures and CVE numbers refused when a text is saved? | F9, F11, F13 | Yes |
| Are the limits for time and cost met? | N4, N5, N6, N12 | As stated there |
| Does data expire on time, without names of persons in it? | N9, N10 | 100% |
| Can a small test source be added without changing the others? | N11 | Yes |

This needs:

- **Made-up data** for 42 applications and 13 weeks, with known problems planted in it: broken and empty sources, duplicates, unknown records, applications without a website, an SLO or any request, titles with hidden instructions, and titles with CVE numbers.
- **At least 12 report test cases** with known facts, among them a quiet week, a week with many problems, and one with missing data.
- **A result report** that shows each result against its target.

Checks without AI run after every change. The report checks run after changes to the reports and before each release.

**By the users**

- Users give stars to reports, and report scores that seem wrong.
- The developers look at low ratings and reported scores, and add these cases to the tests. If a rule seems unfair, the owner of the score rules decides.

## Deliverables

**First version,** on a developer's computer with made-up data

| # | Deliverable |
|---|---|
| 1 | Made-up data, and a local MCP server for each of the six sources |
| 2 | Service catalog with 42 applications |
| 3 | Collection from all six sources, on schedule and on request |
| 4 | Scores with explanations and history |
| 5 | Web app with all views, a simulated security role and feedback |
| 6 | Weekly and monthly reports with review |
| 7 | AI drafts for collection plans, with approval |
| 8 | Evaluation with a result report |
| 9 | Instructions to set it up, run it and evaluate it |

This version is done when:

- all targets that don't depend on AI texts are met
- no vulnerability details and no hidden instructions get through
- the target for the AI texts is met. If it is still missed after two rounds of corrections, the person who ordered the first version decides whether to accept the result
- someone else has started it with the instructions

**Later**

| # | Deliverable |
|---|---|
| 10 | Connection to the real MCP servers, one source at a time |
| 11 | Hosting, sign-in and real roles |
| 12 | Sending approved reports by email |

## Assumptions

These were chosen while writing this plan, and aren't in the original requirement.

- **Suspicious data (F8):** the limit of half of the applications
- **Definitions:** all values in the table of definitions
- **Speed, time and cost:** the numbers in N4, N6 and N12
- **Evaluation:** the targets
- **Time to mitigate:** 60 minutes for all applications, taken from an example in the original requirement
- **Calculation:** the rules in the list "Calculation"
- **Reports:** one weekly report for each organization
- **Persons:** only teams are shown as owners, and no names of persons are stored
- **S360:** titles of its items are visible to everyone
- **Reviewers:** in the first version, anyone can review and approve a draft
- **Service catalog:** in the first version, developers maintain it, and it has no page for editing
- **Feedback:** kept for 13 months, and comments are visible only to the developers

## Open questions

| # | Question | Who can answer | Needed before |
|---|---|---|---|
| 1 | Who owns and approves the score rules, weights and colors? | Engineering leadership | Use with real data |
| 2 | Which MCP tools do the real servers offer, with which limits and access rights? | Owners of the six systems | Deliverable 10 |
| 3 | Who approves storing the real data and sending it to an AI model? | Security and privacy | Deliverable 10 |
| 4 | Who gets the security role, and who may approve reports? | Security, and engineering leadership | Deliverable 11 |
| 5 | Who owns the product and the service catalog after launch? | Engineering leadership | Deliverable 11 |
| 6 | May everyone who can sign in see all applications, or do the access rights of each source apply? | Security, and owners of the six systems | Deliverable 11 |
