# Review of the AICA design

Reviewed: [DESIGN.md](DESIGN.md) against [PLAN.md](PLAN.md), round 3, 26 December 2026

## Verdict

**Ready to be final.** All 21 findings are closed. What couldn't be checked is listed in section 16 of the design, with the step that needs it.

## Rounds

| Round | Date | New findings | Closed | Still open |
|---|---|---|---|---|
| 1 | 26 December 2026 | 14 | 14 | 0 |
| 2 | 26 December 2026 | 6 | 6 | 0 |
| 3 | 26 December 2026 | 1 | 1 | 0 |

## What was checked

| Claim | Result |
|---|---|
| `azure-ai-textanalytics` 5.4.0 works with the existing Foundry account and Entra ID sign-in | Yes. Positions in the text are right, also after emojis |
| Azure Language finds names, addresses and companies | Yes, all 14 in 15 made-up messages, including lower case and names from several languages. The sample is too small to prove 95% |
| 5,120 characters per text, 5 texts per request | The documentation says so. A longer text was refused |
| 25 containers per database, expiry per item | Confirmed in the documentation |
| Model names and limits | Match the live deployments |

**Not checked:** quality of the labels, real cost and time, and the bots' real records.

## Decisions

| # | Finding | Decision by the user | Also in the plan? |
|---|---|---|---|
| D1 | 6 | If the AI step still notices personal data, the conversation is held back | Yes, F3 |
| D2 | 8 | Visitors who wrote nothing are counted separately | Yes, F4 and F8 |
| D3 | 1 | The 20% check applies to each bot | Yes, N8 |
| D4 | 2 to 5, 7, 9 to 14 | Applied with the suggested fixes | Not needed |
| D5 | 15 to 20 | Applied with the suggested fixes | Yes, N3, N6 and the 20% limit |
| D6 | None | The design is marked as final | No |

## Closed findings

| # | Round | Finding | How it was closed |
|---|---|---|---|
| 1 | 1 | The 20% check counts both bots together | Check each bot separately. Say so in the plan (N8) |
| 2 | 1 | The chat compares "this week" with the whole last week | Compare the same days of both weeks, and say that the week isn't over |
| 3 | 1 | Only the confidence of intent and outcome is checked | Every step returns a confidence, and the lowest one decides |
| 4 | 1 | A report can be rebuilt although some of its conversations are gone | The report keeps the list of its conversations. Rebuilding is allowed only if all still exist, or a person removed the missing ones |
| 5 | 1 | The number check refuses correct texts | Ignore numbers that are part of a known product name or a date in the data. Compute differences and percentages beforehand, so that the text can use them |
| 6 | 1 | The last check of masking runs the same rules again on their own output | `analyze` reports personal data that it still notices; the conversation is held back |
| 7 | 1 | A name found once is masked in all messages | Outside the place where it was found, mask a single word only with the same capital letters, and never if it is a common English word on a short list |
| 8 | 1 | Conversations without a customer message, and extremely long ones, aren't covered | Empty conversations are counted separately; over 30,000 tokens are set aside |
| 9 | 1 | Loading the samples again moves their dates, but the hash may stay the same | The hash includes the time of the last message. The loader refuses to load twice unless told to, and then clears AICA's sample results too |
| 10 | 1 | If a conversation is deleted at the source, ratings that link to it stay | Use the same deletion for both cases |
| 11 | 1 | The collecting check uses the same checkpoint and lock as real runs | One checkpoint per bot. The test bot has its own checkpoint and lock |
| 12 | 1 | The cost of a run is known only in memory | Save the cost each time the lock is renewed. After a crash, the next run continues with that amount |
| 13 | 1 | It isn't said how stored conversations are analyzed again after a change, or when all 1,000 are analyzed | Use only the 120 labeled conversations until step 10. Add the command `collect --again` for later changes. It respects the cost limit and reviews |
| 14 | 1 | The list of test data has no minimum for wrongly declined or redirected questions | At least 25 of the 120 |
| 15 | 2 | While AICA is paused at the cost limit, a run stops before it deletes anything | Deletions and withdrawn consent are handled first in every run, also when paused, because they cost nothing. For withdrawn consent, the transcript, the company and the score are deleted at once. The new analysis follows when AICA may spend again |
| 16 | 2 | It isn't said what happens to the old result if a continued conversation is then held back or fails | One record per conversation: the new status replaces the old result, and the old transcript is deleted |
| 17 | 2 | The 20% limit covers only the review list, not conversations that are held back | Change the plan: "At most 20% of the test conversations go to the review list or are held back" |
| 18 | 2 | Deletions follow the source once a day, but the plan gives no time | Add to the plan (N3): "within one day", as long as AICA is running |
| 19 | 2 | Two diagrams don't match the text: empty conversations are never recorded, and noticed personal data has no path in the analysis workflow | Add both paths |
| 20 | 2 | "Only new content overwrites a reviewed result" contradicts the rule for withdrawn consent | Withdrawn consent also replaces a reviewed result |
| 21 | 3 | With consent, the company name could also stand in the summary, and from there reach reports, chat answers and ratings, where withdrawn consent wouldn't remove it | The name is stored in one field only; code replaces it in the summary. Follows from the agreed rule on withdrawn consent |
