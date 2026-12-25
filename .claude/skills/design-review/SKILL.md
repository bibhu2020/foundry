---
name: design-review
description: Reviews a project's DESIGN.md against its PLAN.md in two or three rounds until it is ready to be final, checks its claims against the repository, infrastructure, data and libraries, and records every finding, decision and fix in DESIGN_REVIEW.md. Use this skill whenever the user wants to review, check, challenge or finalize a DESIGN.md, an architecture or a technical design, asks "is the design ready?", "what could go wrong with this design?" or "review the design again", or asks to create or update DESIGN_REVIEW.md, even if they don't name the skill. Not for writing a design (use design-build), reviewing a plan (use plan-review) or reviewing code.
---

# Review design

Review `<project>/_docs/DESIGN.md` in two or three rounds, fix it together with the user, and record the work in `<project>/_docs/DESIGN_REVIEW.md`.

The documents of a project follow each other: **PLAN.md → DESIGN.md → IMPLEMENTATION.md → code**. The earlier one wins. A review answers two questions: does the design meet the plan, and would it really work?

Change only `DESIGN.md`, `DESIGN_REVIEW.md`, and `PLAN.md` where the user agrees. Don't write project code or change anything in the cloud.

## Before the first round

1. **Find the project.** Use the one the user named or is working in. In this repository, projects are folders such as `agents/<number>.<name>/`. If there is no `DESIGN.md`, suggest `design-build`. If there is no `PLAN.md`, say that the design can't be checked against requirements, and ask how to go on.
2. **Read the plan and the design completely.** If the plan is still a draft, say so, because changes in it will change the design.
3. **Look for `DESIGN_REVIEW.md`.** If it exists, continue it: keep its numbers and history, and start with the next round.

## Each round

### 1. Review

Read the whole design again each time, as if you had to build from it and knew nothing else. If you wrote it yourself, be extra critical: you will tend to read what you meant instead of what is there.

| Round | Focus |
|---|---|
| 1. Does it meet the plan, and would it work? | Requirements, the main flows, and claims that can be checked |
| 2. Does it hold together? | Whether the fixes from round 1 are right and complete, what they broke, and failures and edge cases |
| 3. Is it ready? | Only what still blocks the next step. Skip this round if round 2 found nothing important |

**Against the plan**

- Every requirement, target and deliverable is met, in the section that the design names.
- Nothing contradicts the plan or goes beyond it.

**Would it work?** Most serious problems don't show when you read section by section. They show when you follow something through all of them:

- **Follow the data.** Take one item from its source through every step to where it is used, then change it, then delete it. Is each field that is written also used? Is each field that is used also written?
- **Follow a request.** Take a normal, an unclear and a failing one, from the user and back. Use real examples from the project's data, including unusual ones.
- **Follow time.** What happens if a step runs twice, stops halfway, or two people run it at once? What is left after the time limit for keeping data has passed, and does a report still need it?
- **Follow the numbers.** Do limits, sizes, targets and time budgets fit together? Try the extremes, such as one very long item.
- **Follow the build order.** Does each step need only what earlier steps provide, and can it be checked at that point?

**Are the claims true?** Check what you can, because a design often repeats what its author believed:

- the repository and infrastructure files: names, sizes, limits and access rights
- current documentation or the installed package: whether a feature exists in this version and tier, and who publishes it
- the project's data: formats, labels and exceptions

Reading is fine. If you need to try something, do it in a temporary folder outside the repository. Say in the review what you checked and what you couldn't.

**Safety**

- Secrets and personal data: in files, user input, logs, reports and copies that other services keep. Can a false alarm be corrected?
- Access: where does the user's identity come from, and can it be faked?
- For AI: is a rule that must always hold enforced in code, not only in a prompt? Could a check pass although the result is wrong, for example because it compares an AI's output with its own earlier output?
- Can instructions hidden in the data change what the solution does?

**Simplicity**

- Is there a part, service or pattern that no requirement needs? Suggest removing it. A design isn't better because it has more in it.

Report only what would change what gets built, tested or approved. Don't report matters of taste, don't suggest a different architecture unless this one can't meet the plan, and don't invent findings to fill a round. "Nothing important found" is a good result.

### 2. Record

Create or update `DESIGN_REVIEW.md` **before** you change the design, so that it shows what was found and why. For each finding give the section, what goes wrong in practice, and a concrete fix.

| Level | Meaning |
|---|---|
| **Must fix** | A requirement isn't met, or it would fail, lose data or cause harm |
| **Should fix** | Unclear, incomplete or contradictory, but the result would probably still work |
| **Later** | Matters only before a later step, such as hosting. Say which step |

### 3. Decide

Show the user the findings, most important first, in plain words and with a recommendation for each. Then ask, in one go:

- **Decisions only they can make:** cost, a new service, how long data is kept, who may do what, or a trade-off they would notice. Offer choices. Use the AskUserQuestion tool if you have it, at most 4 questions at a time.
- **Changes to the plan,** if a finding shows that a requirement is missing or wrong. Suggest the wording.
- **Permission to apply the rest** with your suggested fixes.

Don't change the documents before they answer. If a short answer could mean two things, say how you understood it. If they reject a finding, close it with their reason and don't raise it again.

### 4. Fix

1. Change the plan first where that was agreed, then the design.
2. Change **every** place a fix affects: requirement table, decisions, diagrams, steps, storage, security, failures, tests, files, build order and open questions. Forgotten places are the most common new finding in the next round.
3. Check that the diagrams still have valid Mermaid syntax, and that references between sections and to files are right. If you can't check the diagrams with a tool, say so.
4. Update `DESIGN_REVIEW.md`: the state of each finding, how it was closed, the decisions, and the line for this round.
5. Tell the user in a few lines what changed and what is still open, then start the next round.

## When to stop

Stop when a round leaves no open "must fix" or "should fix" finding, at the earliest after round 2, because the fixes from round 1 need a check. Stop after round 3 in any case. If something important is still open then, more reading won't help: say which decision or test is missing.

Then:

1. Write the verdict in `DESIGN_REVIEW.md`: **ready to be final**, or **not ready**, with the reason in one sentence.
2. Make sure that open "later" findings and everything you couldn't check are in the design's open questions, with the step they block.
3. Ask the user whether to mark the design as final. Change its status only when they say so.
4. Once it is final, offer to delete `DESIGN_REVIEW.md`, since its work is done. Say whether Git has a copy, and delete it only if they agree.

## DESIGN_REVIEW.md

Keep one file for all rounds, and update it instead of adding a new report each time. A finding keeps its number for good, also when it moves to "Closed".

```markdown
# Review of the <project> design

Reviewed: [DESIGN.md](DESIGN.md) against [PLAN.md](PLAN.md), round <n>, <date>

## Verdict

**<Ready to be final | Not ready yet>.** <The reason in one or two sentences.>

## Rounds

| Round | Date | New findings | Closed | Still open |
|---|---|---|---|---|
| 1 | <date> | 12 | 10 | 2 |

## What was checked

<Which claims were checked, and against what. What couldn't be checked.>

## Open findings

| # | Level | Section | Finding | What goes wrong | Suggested fix or decision needed |
|---|---|---|---|---|---|

## Decisions

| # | Finding | Decision by the user | Also in the plan? |
|---|---|---|---|

## Closed findings

| # | Round | Finding | How it was closed |
|---|---|---|---|
```

Leave out a section that is empty. Write for someone who wasn't there: simple words, short sentences, and no reference to the conversation.

**Examples of findings**

| # | Level | Section | Finding | What goes wrong | Suggested fix or decision needed |
|---|---|---|---|---|---|
| 2 | Must fix | Ingestion | A failed document isn't tried again | The source reports each change only once, so the document stays missing for good | Save what is needed to fetch it, and start each run with the failed ones |
| 5 | Should fix | Reports | The report counts items that are deleted after a while | The numbers get too low, and nobody notices | Keep the counts separately |
