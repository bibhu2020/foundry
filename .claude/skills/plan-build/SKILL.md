---
name: plan-build
description: Turns a basic idea or requirement into a clear PLAN.md in the project's _docs folder. Interviews the user to find missing details, and captures functional and non-functional requirements, evaluation and deliverables. Use this skill whenever the user wants to plan, scope or write down requirements for a new project, agent, app or feature, says things like "I want to build...", "let's put together a plan" or "capture the requirements", or asks to create, extend or fill gaps in a PLAN.md, even if they don't name the skill. Not for technical design, pseudocode or writing code.
---

# Plan build

Turn a rough requirement into `<project>/_docs/PLAN.md`: a short business document that says **what** is needed and **how we know it works**.

The documents of a project follow each other: **PLAN.md → DESIGN.md → IMPLEMENTATION.md → code**. The plan comes first and depends on nothing, so a gap or a wrong guess here is repeated in everything after it. That is why you ask before you write, and why guesses must be visible.

This skill ends with the plan. Don't write a design or code, install anything, or create other files, even if the user describes technology. "Use Node.js for the frontend, and build it to run locally" is a requirement to record, not a request to start coding.

## 1. Find the project and what is already known

1. **Project folder.** Use the one the user named or is working in. In this repository, projects are folders such as `agents/<number>.<name>/`. If it isn't clear, suggest a folder name and confirm it with your first questions.
2. **Existing plan.** If `_docs/PLAN.md` exists, read it and extend it. Keep what the user already decided, and never replace the file without asking. If it is marked final, change only what they ask for (see "Later changes").
3. **Existing material.** Read files the user points to, and a README or notes in the project folder. Don't ask what they already answer.

## 2. Find the gaps

Go through the checklists below. For each item, decide: known, not relevant, or missing. They are for you. Don't show them to the user or ask about every line.

**Functional: what it does**

- Purpose: the problem, and why it matters now
- Users: who they are, and what they do today
- Main tasks: what a user does from start to finish, and what they get back
- Inputs and sources: where data comes from, in which formats, and how it changes
- Outputs: what is produced, for whom, and what a good one looks like
- Rules: what must always or never happen
- Unhappy paths: missing data, unclear requests, nothing found, a source that is down
- Connections to other systems, and the actions it may take in them
- Scope: what it deliberately doesn't do

**Non-functional: how well it does it**

- Speed: how long a user may wait
- Size: number of users, documents or requests, now and later
- Availability: when it must work, and what happens if it doesn't
- Security and access: sign-in, who may see or do what
- Privacy and retention: personal or confidential data, how long it is kept, where it may be sent
- Quality: how often it must be right, and which mistakes would cause real harm
- Cost limit
- Usability and accessibility: devices, languages
- Operation: who runs it, and what must be logged or reported
- Constraints: required technology, hosting, deadlines, policies

**Easily missed**

These tend to come up only during design, when they cost much more to add. Check each one that fits the project, and raise it yourself, because users rarely think of them:

| If the project... | Check |
|---|---|
| Answers questions with AI | What answers must be based on, and whether they show their sources. What it says when it doesn't know. Whether it may ask back when a question is vague, and how often. Whether it only advises or may also act |
| Has conversations | Whether users can see and continue earlier ones, how long they are kept, and what happens when they get long |
| Copies data from a source | How new, changed and **deleted** items are handled, how fresh the copy must be, and what stops a faulty source from wiping it |
| Uses documents | Which are outdated and how one can tell, whether images matter, and whether everyone may see everything |
| Takes in text from people or files | What happens to passwords and personal data in it, and who can correct a false alarm |
| Sends data to an outside service or AI model | Who approves that |
| Has users other than its developers | Sign-in, feedback from users, who reviews it, and who owns the product after launch |
| Depends on systems you can't reach yet | Whether sample data can stand in for them, so that work can start |

**Evaluation**

Ask how they will know that it works. There are usually two kinds, and people often think of only one:

- **By the developers,** while building and before each release: a fixed set of test cases with known results. For AI, include cases it can't answer, vague ones, and ones where a wrong answer is dangerous.
- **By the users,** in daily use: for example a rating of 1 to 5 stars, and what happens with the low ones.

## 3. Ask the user

Ask only what changes the plan and what you can't find out yourself. People answer a few good questions well and a long form badly.

- Use the AskUserQuestion tool if you have it: up to 4 questions at a time. Otherwise ask a short numbered list.
- **Start with what matters most:** purpose, users, main tasks, scope. Ask about non-functional needs once those are clear, because sensible values depend on them.
- Offer realistic choices, with your recommendation first and a reason. "How fast should it be?" is hard to answer. "Under 5 seconds, under 15 seconds, or a few minutes?" is easy.
- Use plain words. Ask "How long may we keep the conversations?", not "What is the retention NFR?".
- Number your questions if you ask them in text. Users often answer briefly, such as "1. 30 days". If a short answer could mean two things, say how you understood it.
- If the user doesn't understand a question, give a small example from their own project instead of explaining it in other words.
- Build each round on the answers before it. Two or three rounds are usually enough.
- If two answers conflict, say so and ask which one counts.
- If the user says "you decide" or "not sure", choose a sensible value and list it as an assumption.
- If the user wants to stop, stop asking, and write down what is still open.

Before writing, sum up your understanding in a few lines, including your assumptions, and ask whether it is right. A misunderstanding costs one sentence here and a rewrite later.

## 4. Write PLAN.md

Create `_docs/` if needed, and write the file with this structure. Leave out a section or row that doesn't apply. Don't fill it with "N/A".

```markdown
# <Project>: business requirement

Status: **draft**, <date>

## Purpose
<Who it helps, with what, and why. Two or three sentences.>

## Users
<Who uses it, and for what.>

## Functional requirements
| # | Requirement |
|---|---|
| F1 | **<Short name>:** <what it must do, in one or two sentences> |

## Non-functional requirements
| # | Area | Requirement |
|---|---|---|
| N1 | Speed | 95% of answers in under 15 seconds |

## Out of scope
- <What it deliberately doesn't do>

## Technology choices
- <Only what the user decided>

## Evaluation

**By the developers**

| What we check | Covers | Target |
|---|---|---|
| <Question to answer> | F1, N1 | <Number> |

<What is needed for it, such as a set of at least 30 test questions, and when it is run.>

**By the users**
- <How they give feedback, and who does what with it>

## Deliverables

**First version**

| # | Deliverable |
|---|---|
| 1 | <Something that can be shown and checked> |

This version is done when <condition that can be checked>.

**Later**

| # | Deliverable |
|---|---|

## Assumptions
- <A value or decision you chose, which the user should check>

## Open questions
| # | Question | Who can answer | Needed before |
|---|---|---|---|
```

How to write it:

- **What, not how.** "Users can continue earlier conversations" belongs here. Table layouts, class names and algorithms belong in the design.
- **It stands alone.** Don't refer to a design, a review or this conversation. Someone new must understand it.
- **Start small.** Put a first version that can run and be tested early under "First version", for example locally with sample data. Real connections, hosting and other users can come later.
- **Short.** Aim for one or two pages, in simple words and short sentences. One requirement per row.
- **Testable.** Write "95% in under 15 seconds", not "fast". If nobody knows the number yet, make it an open question.
- **Honest.** Never present your own guess as something the user said. It goes under Assumptions.
- **No secrets or personal data.** The repository may be public.

## 5. Check it before handing over

Read the plan as if you had to build from it, and fix what you find:

- Every important requirement has a check with a target, and every check belongs to a requirement.
- Targets don't conflict. For example, answers can't be 90% correct if the right document is found only 85% of the time.
- Every rule that prevents harm is a requirement, not just a remark.
- Each deliverable can be shown to someone, together they cover all the requirements, and the first version has a clear finish line.
- Words such as "outdated", "up to date" or "secure" are defined, or are open questions.
- Nothing technical has slipped in that the user didn't choose.
- Everything the user told you is there, or is listed as out of scope.

Then tell the user where the file is, and list the assumptions and open questions they should look at first. Ask whether they want changes or want to mark it as final.

Change the status to **final** only when the user says so. If only non-blocking questions remain, they can stay in the plan with a note saying which step needs them.

## Later changes

If a new requirement comes up during design or coding, it goes into the plan first, and then into the documents after it. If the plan is final, make the change the user asked for, and tell them what you changed in it.
