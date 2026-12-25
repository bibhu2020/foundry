---
name: plan-review
description: Reviews a project's PLAN.md in two or three rounds until it is ready to be final, and records every finding, decision and fix in PLAN_REVIEW.md next to it. Use this skill whenever the user wants to review, check, challenge, improve or finalize a PLAN.md or a requirements document, asks "is the plan ready?", "what is missing in the plan?" or "review the plan again", or asks to create or update PLAN_REVIEW.md, even if they don't name the skill. Not for writing a new plan from an idea (use plan-build), and not for reviewing a design or code.
---

# Review plan

Review `<project>/_docs/PLAN.md` in two or three rounds, fix it together with the user, and record the work in `<project>/_docs/PLAN_REVIEW.md`.

The documents of a project follow each other: **PLAN.md → DESIGN.md → IMPLEMENTATION.md → code**. A gap found now costs one sentence. The same gap found during design or coding costs a rewrite.

Change only `PLAN.md` and `PLAN_REVIEW.md`. Don't start a design or code.

## Before the first round

1. **Find the plan.** Use the project the user named or is working in. In this repository, projects are folders such as `agents/<number>.<name>/`. If several plans fit, ask which one. If there is none, suggest `plan-build`.
2. **Read all of it**, and any material it is based on that the user points to.
3. **Look for `PLAN_REVIEW.md`.** If it exists, continue it: keep its numbers and history, and start with the next round.

## Each round

### 1. Review

Read the whole plan again each time, as if you had to build from it and knew nothing else. Fixes from the last round can create new conflicts. Each round has its own focus:

| Round | Focus |
|---|---|
| 1. Is it complete? | Missing or vague requirements, scope, safety, evaluation, deliverables |
| 2. Does it fit together? | Conflicts, targets, and whether the fixes from round 1 are right and complete |
| 3. Is it ready? | Only what still blocks the next step. Skip this round if round 2 found nothing important |

What to check:

- **Functional:** purpose, users, main tasks, inputs, outputs, rules, and what happens when something is missing, unclear or down. Is it clear what is out of scope?
- **Non-functional:** speed, size, availability, access, privacy and how long data is kept, cost, operation. Only those that matter for this project.
- **Testable:** could two people disagree about whether a requirement is met? Look for words such as "fast", "secure", "outdated" or "up to date" without a definition or a number.
- **Evaluation:** every important requirement has a check with a target, and every check belongs to a requirement. Both kinds are considered: by the developers with test cases, and by the users in daily use.
- **Consistency:** targets and statements don't contradict each other. For example, answers can't be 90% correct if the right document is found only 85% of the time.
- **Hidden requirements:** a rule that appears only in a test, a remark or a table, but not among the requirements.
- **Deliverables:** together they cover all the requirements, each can be shown to someone, and the first version has a clear finish line.
- **Risk:** what could cause real harm, such as wrong advice, lost data, leaked secrets or people seeing what they shouldn't? Is there a rule against it?
- **Before others use it:** who approves sending or storing the data, who owns the product, and who may sign in?
- **It stands alone:** no references to later documents, no technical design, no guesses presented as decisions, no secrets or personal data. Short, and in simple words.

Report only what would change what gets built, tested or approved. Don't report matters of taste, and don't invent findings to fill a round. "Nothing important found" is a good result.

### 2. Record

Create or update `PLAN_REVIEW.md` **before** you change the plan, so that it shows what was found and why. For each finding give the place, why it matters, and a wording that can be pasted into the plan.

| Level | Meaning |
|---|---|
| **Must fix** | The wrong thing could be built, or nobody could tell whether it works |
| **Should fix** | Unclear or incomplete, but work could start |
| **Later** | Needed only before a later step, such as real data or other users. Say which step |

### 3. Decide

Show the user the findings, most important first, and a recommendation for each. Then ask, in one go:

- **Decisions only they can make,** such as limits, scope, owners or how long data is kept. Offer realistic choices. Use the AskUserQuestion tool if you have it, at most 4 questions at a time.
- **Permission to apply the rest** with your suggested wording.

Don't change the plan before they answer, because it holds their decisions, not yours. If they answer briefly and it could mean two things, say how you understood it. If they reject a finding, close it with their reason and don't raise it again.

### 4. Fix

1. Apply what was agreed to `PLAN.md`. Change every place it affects, such as the requirement, its check and the deliverable. Keep the style and numbering of the plan.
2. Update `PLAN_REVIEW.md`: the state of each finding, how it was closed, the decisions, and the line for this round.
3. Tell the user in a few lines what changed and what is still open, then start the next round.

## When to stop

Stop when a round leaves no open "must fix" or "should fix" finding, at the earliest after round 2, because the fixes from round 1 need a check. Stop after round 3 in any case. If something important is still open then, more reading won't help: say which decision is missing and who can make it.

Then:

1. Write the verdict in `PLAN_REVIEW.md`: **ready to be final**, or **not ready**, with the reason in one sentence.
2. Make sure that open "later" findings are in the plan's open questions, so that they aren't lost.
3. Ask the user whether to mark the plan as final. Change its status only when they say so.
4. Once it is final, offer to delete `PLAN_REVIEW.md`, since its work is done. Say whether Git has a copy, and delete it only if they agree.

## PLAN_REVIEW.md

Keep one file for all rounds, and update it instead of adding a new report each time. A finding keeps its number for good, also when it moves to "Closed".

```markdown
# Review of the <project> plan

Reviewed: [PLAN.md](PLAN.md), round <n>, <date>

## Verdict

**<Ready to be final | Not ready yet>.** <The reason in one or two sentences.>

## Rounds

| Round | Date | New findings | Closed | Still open |
|---|---|---|---|---|
| 1 | <date> | 8 | 6 | 2 |

## Open findings

| # | Level | Where | Finding and why it matters | Suggested wording or decision needed |
|---|---|---|---|---|

## Decisions

| # | Finding | Decision by the user |
|---|---|---|

## Closed findings

| # | Round | Finding | How it was closed |
|---|---|---|---|
```

Leave out a section that is empty. Write for someone who wasn't there: simple words, short sentences, and no reference to the conversation.

**Example of a finding**

| # | Level | Where | Finding and why it matters | Suggested wording or decision needed |
|---|---|---|---|---|
| 3 | Must fix | Evaluation | The right document must be found in 85% of cases, but 90% of answers must be correct. Without the right document an answer can't be correct, so the two targets conflict | Raise the target for finding the document to 95% |
