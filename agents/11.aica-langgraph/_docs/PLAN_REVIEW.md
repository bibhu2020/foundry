# Review of the AICA plan

Reviewed: [PLAN.md](PLAN.md), round 3, 26 December 2026

## Verdict

**Ready to be final.** All 16 findings are closed. What is still unknown is listed in the plan's open questions and doesn't block the design.

## Rounds

| Round | Date | New findings | Closed | Still open |
|---|---|---|---|---|
| 1 | 26 December 2026 | 13 | 13 | 0 |
| 2 | 26 December 2026 | 3 | 3 | 0 |
| 3 | 26 December 2026 | 0 | 0 | 0 |

## Decisions

| # | Finding | Decision by the user |
|---|---|---|
| D1 | 1 | At most 20% of the test conversations may go to the review list |
| D2 | 3 | Customers who leave silently are judged by the bot's answer |
| D3 | 4 | Anyone who sees a missed name can remove the conversation from AICA at once |
| D4 | 2, 5 to 13 | Applied with the suggested wording |
| D5 | 14 to 16 | Applied with the suggested wording. The plan stays final |

## Closed findings

| # | Round | Finding | How it was closed |
|---|---|---|---|
| 1 | 1 | Uncertain results are left out of the reports, but there is no limit on how many | At most 20%, checked in the evaluation |
| 2 | 1 | The checks ask only whether these are found | Both found and right, 85% each |
| 3 | 1 | "Whether they got it" isn't defined | Outcomes defined in a table |
| 4 | 1 | 5% of names and addresses may be missed, but N2 promises that only masked text is shown | Removal added to F3 and checked |
| 5 | 1 | A customer can withdraw consent after a lead was stored | Added to F6 and to its check |
| 6 | 1 | Only the figures in the reports are checked | New check, 95% |
| 7 | 1 | A "why" question can lead to an invented reason, and managers may act on it | Added to F10 |
| 8 | 1 | Chats are not saved, but a low rating is useful only with its question and answer | Exception added to F10 |
| 9 | 1 | The start date has no limit, but conversations are deleted after 90 days | Limit added to F1, start of each period to N3 |
| 10 | 1 | Nothing says when a weekly report must be ready | Added to N5 |
| 11 | 1 | These requirements have no check: only masked text in the web app (N2), expiry and no quotes (N3), a new bot without changing the analysis (N7), and the web app and ratings (F11, F12) | Three rows added |
| 12 | 1 | Leads, reviews and conversations are sensitive in different ways, but nothing says who may see or change what | Open question 8 |
| 13 | 1 | Nobody is named as the owner of AICA | Open question 9 |
| 14 | 2 | A removed conversation would be collected again by the next run | Added to F3 and to its check |
| 15 | 2 | "Wrongly declined or redirected" isn't defined | Definition added below the requirements |
| 16 | 2 | The severity of feedback has no definition and no check | Table and check added, 85% |
