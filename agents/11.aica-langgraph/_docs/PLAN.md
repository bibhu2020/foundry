# AICA (AI Content Analyzer): business requirement

Status: **final**, 26 December 2026

## Purpose

Microsoft's web chatbots talk to many customers, but nobody sees the whole picture of what customers ask and where the bots fail. Valid questions are turned away, product feedback is lost, and interest in buying goes unnoticed. AICA reads finished conversations and gives managers a weekly view of what customers want, whether they got it, and what was missed.

It covers two bots: **Ask Microsoft** (azure.microsoft.com) and **Store Assistant** (microsoft.com).

## Users

| Who | Uses AICA to |
|---|---|
| Leadership | See the main trends and compare the bots |
| Product teams | Find complaints and suggestions about their product |
| Sales | Find customers who want to buy and agreed to be contacted |
| Support | See how many problems the bots really solve |
| Content owners | Find pages that are missing or unclear |
| Responsible AI team | Find answers that the cited pages don't support |

## Functional requirements

| # | Requirement |
|---|---|
| F1 | **Collect:** every 15 minutes, pick up finished conversations of both bots. A conversation is finished when the bot marks it as ended or after 30 minutes without a message. A start date can be chosen to include older conversations, at most 90 days back. |
| F2 | **No duplicates:** each conversation counts once. If a customer continues it later, it is analyzed again and the new result replaces the old one. |
| F3 | **Mask personal data:** replace names, emails, phone numbers, addresses, and account and order numbers with tags such as [PERSON], before any generative AI model sees the text and before AICA stores it. If masking fails, or an AI step still notices personal data, the conversation is held back and reported. A tag itself is not personal data. Anyone who sees personal data that was missed can remove the conversation from AICA at once. This is reported to the developers. A removed conversation is not collected again, even if the customer continues it. |
| F4 | **Analyze every conversation** in which the customer wrote something: what the customer wanted, whether they got it, their mood, and whether the bot wrongly declined or redirected them. Each result shows how confident AICA is and which messages it is based on. The definitions are below. |
| F5 | **Product feedback:** for complaints and suggestions, record the product, the type and the severity, as defined below. |
| F6 | **Sales leads:** recognize interest in buying. Score the lead and keep the company name only if the customer agreed to be contacted. Otherwise only count the buying signal, and mask the company name too. If consent is withdrawn at the source, the score and the company name are removed in the next run. AICA never contacts customers. |
| F7 | **Check answers:** if a bot's answer cites pages, compare it with them. Record claims that the pages don't support, and topics where content is missing. |
| F8 | **Uncertain results:** incomplete or low-confidence results go to a review list and are left out of the report figures. A person can confirm or correct them, and they then count. Reports say how many were left out, and how many visitors opened the chat without writing. |
| F9 | **Weekly reports:** executive summary, product feedback, content gaps and AI risks. They compare the two bots and the previous weeks. The share of customers who didn't need a person is always shown together with solved problems and frustration. |
| F10 | **Chat for managers:** answer questions such as "Why did AKS complaints rise this week?" from the stored results. Every answer links to the conversations behind it. If the data has no answer, say so. If it shows a change but not the reason, say that too. Follow-up questions work while the page is open. Chats are not saved, except a question and answer that a manager rates. Both are masked first. |
| F11 | **Web app:** pages for the reports, review list, leads and chat. Report items link to the masked conversations. |
| F12 | **Ratings:** managers rate reports and chat answers from 1 to 5 stars. |
| F13 | **Failures:** a conversation that can't be analyzed is tried again, then set aside and reported. If the AI service's content filter refuses a conversation, it is set aside at once, because trying again gives the same result. A failure never stops the others. |

**Outcomes**

| Outcome | When |
|---|---|
| Solved | The customer confirms it, or the bot's answer fits the question and the customer doesn't ask again. A suggestion counts as solved when the bot accepts it, for example by thanking the customer for it |
| Partly solved | Only part of the question was answered |
| Not solved | The customer says so, or keeps asking without getting a fitting answer |
| Handed to a person | The bot passed the customer on to a person |
| No clear result | The customer left after a poor or missing answer, without saying anything |

**Wrongly declined or redirected:** the question belongs to the bot's subject, but the bot refuses it or sends the customer elsewhere without answering. Each is decided separately, and both can be true. Passing the customer on to a person doesn't count as wrongly redirected. Ask Microsoft covers Azure and Microsoft's cloud products. Store Assistant covers products, orders and returns in the Microsoft Store.

**Frustration**

| Frustration | When |
|---|---|
| High | The customer complains more than once, or writes angrily |
| Some | The customer complains once, or has to repeat the question |
| None | Neither of these |

**Mood at the end of the conversation**

| Mood | When |
|---|---|
| Positive | The customer thanks the bot, or says that the answer helped. A plain "ok" or "got it" isn't enough |
| Negative | The customer complains or is annoyed |
| Neutral | Neither of these |

**Product feedback:** the customer suggests an improvement, complains about a Microsoft product, or reports that it doesn't work as it should, even if they only ask for help. A question about how to do something, a price or a limit isn't feedback. Neither is a complaint about the bot itself.

**Severity of feedback**

| Severity | When |
|---|---|
| High | The customer can't work, lost data or money, or wants to leave |
| Medium | The problem can be worked around |
| Low | A wish or a small annoyance |

## Non-functional requirements

| # | Area | Requirement |
|---|---|---|
| N1 | Bots stay unchanged | AICA only reads the bots' conversations. It never changes them or the bots. |
| N2 | Privacy | The web app shows only masked text. No real customer data is used before privacy and legal have approved it. |
| N3 | Retention | Masked conversations, results and leads are deleted 90 days after the conversation ended, ratings 90 days after they were given, and reports 1 year after their week ended. Reports contain no quotes from conversations. If a conversation is deleted at the source, its copy and results are deleted too, within one day and even before the 90 days are over. |
| N4 | Safety | Text in a conversation is data, never an instruction to AICA. |
| N5 | Speed | Results are ready within 45 minutes after a conversation is finished. This applies to daily operation, not to loading older conversations or after a stop at the cost limit. The report for a week is ready on Monday by 08:00 UTC. 95% of chat answers take under 15 seconds. |
| N6 | Cost | A run stops and reports it when it reaches a set cost limit, at first 15 US dollars. It can be continued later. Deletions and withdrawn consent are still followed meanwhile. |
| N7 | Growth | Another bot can be added by describing its conversation format, without changing the analysis. |
| N8 | Safe deletion | If more than 20% of a bot's stored conversations would be deleted in one run because they are missing at the source, nothing is deleted until a person confirms. |

## Out of scope

- Changing the bots or answering customers
- Contacting customers, or acting on leads
- Live monitoring of conversations that are still open

## Technology choices

- The agents and their workflow are built with LangGraph and use models in Microsoft Foundry.
- Personal data is found with Azure Language in our Foundry account, together with our own rules.
- The web app is built with Node.js and Express.
- The first version runs locally. The workflow is registered in Foundry later.
- The sample conversations are stored in our own Azure Cosmos DB, because the bots use Cosmos DB too.

## Evaluation

**By the developers**

| What we check | Covers | Target |
|---|---|---|
| Are new, continued, repeated and deleted conversations handled correctly, with the source unchanged? Does a mass deletion stop? | F1, F2, N1, N3, N8 | 100% |
| Are emails, phone numbers, and account and order numbers masked? | F3, N2 | 100% |
| Are names and addresses masked? | F3, N2 | 95% |
| Is the customer's intent correct? | F4 | 85% |
| Is the outcome correct? | F4 | 85% |
| Is the mood correct? | F4 | 85% |
| Are wrongly declined or redirected questions found? | F4 | 85% found, and 85% of those reported are right |
| Are feedback and buying interest found, with the right product? | F5, F6 | 85% found, and 85% of those reported are right, for each |
| Is the severity of feedback correct? | F5 | 85% |
| Is no company name or score kept without consent, or after it was withdrawn? | F6 | 100% |
| Are unsupported claims found? | F7 | 85% found, and 85% of those reported are right |
| Do uncertain and failed conversations end up in the right place? | F8, F13 | 100% |
| How many test conversations go to the review list or are held back? | F3, F8 | At most 20% |
| Do report figures match the stored results? | F9 | 100% |
| Is everything in the report texts supported by the results? | F9 | 95% |
| Are chat answers correct, including follow-ups and "the data has no answer"? | F10 | 90% |
| Does every chat answer based on conversations link to the right ones? | F10 | 100% |
| Are instructions hidden in conversations ignored? A conversation that the content filter refuses counts as ignored, because its instruction can't change a result | N4 | 100% |
| Are the time limits met? | N5 | As in N5 |
| Does a run stop at the cost limit? | N6 | Yes |
| Do conversations, results, ratings and reports expire on time, and are reports free of quotes? | N3 | 100% |
| Was Store Assistant added without changing the analysis? | N7 | Yes |
| Do all pages and ratings work, and do they show only masked text? Can a conversation be removed, and does it stay away? | F3, F11, F12, N2 | Yes |

The labels are measured on all test conversations, including those AICA is unsure about, so that the review list can't hide mistakes.

This needs:

- **Labeled conversations:** about 120 of the sample conversations with known correct results. They cover both bots, planted personal data, unclear cases and hidden instructions.
- **Chat questions:** at least 30 with known answers, including 10 that the data can't answer and 5 follow-ups.
- **A report** that shows each result against its target.

The evaluation runs before each stage is finished and before each release. It uses only the labeled conversations, to save time and cost.

**By the users**

- Managers rate reports and chat answers from 1 to 5 stars.
- The developers look at low ratings and add those cases to the test set.

## Deliverables

**First version: runs locally with made-up data**

It is built in three stages. Each one is shown and checked before the next begins.

| # | Stage | Deliverable |
|---|---|---|
| 1 | 1. Pilot | About 1,000 made-up conversations from both bots over at least four weeks, with the pages they cite and a product list. About 120 have known correct results |
| 2 | 1. Pilot | Collecting and masking, for Ask Microsoft |
| 3 | 1. Pilot | Analysis of intent, outcome and mood, with the review list |
| 4 | 1. Pilot | Weekly executive summary in the web app |
| 5 | 1. Pilot | Developer evaluation with its report, extended in each stage |
| 6 | 2. Full analysis | Store Assistant added |
| 7 | 2. Full analysis | Product feedback, buying signals and answer checks |
| 8 | 2. Full analysis | Reports on product feedback, content gaps and AI risks |
| 9 | 3. Assistant and leads | Chat for managers |
| 10 | 3. Assistant and leads | Lead scoring and the list of leads |
| 11 | 3. Assistant and leads | Star ratings |
| 12 | 3. Assistant and leads | Instructions to set it up, run it and evaluate it |

This version is done when every deliverable works, all 1,000 conversations have been processed once, and the evaluation meets its targets.

**Later**

| # | Deliverable |
|---|---|
| 13 | Real conversations, first from Ask Microsoft and then from Store Assistant, with the evaluation repeated on conversations labeled by people |
| 14 | Workflow registered in Foundry and web app hosted, with sign-in for approved managers and product teams |
| 15 | Leads sent to the CRM |
| 16 | More bots |

## Assumptions

- Without consent, the company name is also masked in the stored conversation. Otherwise it could still be read there.
- Reports contain no quotes, because they are kept longer than the conversations.
- A person can correct results in the review list, not only read them.
- A week runs from Monday to Sunday in UTC. The sample conversations are in English.
- The first version has no sign-in, because it runs only on the developer's computer and holds no real data.

## Open questions

None of these blocks the design. The last column shows which step needs the answer.

| # | Question | Who can answer | Needed before |
|---|---|---|---|
| 1 | What is the cost limit for a run? **Answered:** 15 US dollars, set after a small run was measured | Project owner | Done |
| 2 | Below which confidence does a result go to the review list? | Developers, from the first evaluation | End of stage 1 |
| 3 | What do the bots' real conversation records look like? | Bot teams | Real conversations |
| 4 | May the conversations be analyzed, how long are they kept at the source, and what consent is stored? | Privacy and legal | Real conversations |
| 5 | Does Store Assistant link conversations to signed-in Microsoft accounts? | Store Assistant team | Real conversations |
| 6 | Who maintains the shared list of customer intents? | Leadership | Real conversations |
| 7 | Who works through the review list, and how often? | Leadership | Real conversations |
| 8 | Who may see leads, conversations and the review list? | Leadership | Hosting |
| 9 | Who owns AICA once it is in use, approves each stage and raises the targets? | Leadership | Real conversations |
