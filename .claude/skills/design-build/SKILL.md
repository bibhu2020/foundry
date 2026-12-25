---
name: design-build
description: Creates or updates a project's DESIGN.md from its PLAN.md. Explains how the solution works - architecture, flows with diagrams, components, storage, security, failures, evaluation, infrastructure and build order - and shows how every plan requirement is met. Use this skill whenever the user wants a design, architecture or technical approach for a planned project, says things like "create the DESIGN.md", "design this", "how should we build it" or "update the design from the plan", or asks to add a flow or decision to a DESIGN.md, even if they don't name the skill. Not for writing requirements (use plan-build), pseudocode or code.
---

# Design build

Turn `<project>/_docs/PLAN.md` into `<project>/_docs/DESIGN.md`: a document that says **how** the solution works and **why** it was built that way.

The documents of a project follow each other: **PLAN.md → DESIGN.md → IMPLEMENTATION.md → code**. The earlier one wins. So the design meets every requirement of the plan, adds none of its own, and leaves pseudocode, prompts and settings to the implementation document.

This skill ends with the design. Don't write project code, not even a trial version, and don't create or change anything in the cloud. A statement such as "use LangGraph" or "it runs locally first" is input for the design, not a request to start coding.

## 1. Read the plan

1. **Find the project.** Use the one the user named or is working in. In this repository, projects are folders such as `agents/<number>.<name>/`. If there is no `PLAN.md`, suggest `plan-build`.
2. **Read the whole plan** and list every requirement, target, limit and deliverable. This list becomes the first table of the design.
3. **Check its status.** If the plan is still a draft, say so and ask whether to continue, because changes in it will change the design.
4. **If `DESIGN.md` exists,** read it and update only what the plan or the user's request changes. Keep the decisions that still hold.

**If the plan has a gap or a conflict,** don't fill it silently in the design. Suggest the wording for the plan, ask the user, and change the plan first. A safeguard or feature that you think is missing goes the same way.

## 2. Find out what is really there

A design built on wrong assumptions fails while coding, so check before you decide. Reading is fine; changing isn't.

- **The repository:** its structure, conventions, similar projects, and shared settings and dependencies. Follow what exists unless there is a reason not to.
- **The infrastructure code:** which services, sizes, limits and access rights exist already. Reuse them where they fit. Look at free tier limits, shared quotas and things that can't be changed later, such as a database's partition key.
- **Libraries and services:** look up current documentation for what the design depends on. Check that a feature exists in the version and tier you would use, and who publishes a package. Don't rely on memory.
- **The data:** open some real or sample files. Their formats, labels and exceptions decide a lot.

Keep three things apart in the design: what you checked, what a source says, and what you assume. What you couldn't check goes into "To confirm".

## 3. Decide

**Choose the simplest solution that meets the plan.** Few parts, common tools, and no component, service or pattern that no requirement needs. Something that might be useful later is mentioned under "later" at most.

- For each main decision, note the reason, and the alternative if it was close.
- Prefer fixed steps that can be tested over an AI that decides freely, where both would do.
- Put checks in code where a rule must always hold. A prompt alone can't guarantee it.
- Design the first version so that the later deliverables, such as hosting or real data, fit in without a rewrite. Don't build them yet.

Ask the user only about decisions that are theirs: cost, a new service, how long data is kept, or a trade-off they would notice. Offer choices with your recommendation first, at most 4 at a time, using the AskUserQuestion tool if you have it. Decide the rest yourself and record why.

## 4. Write DESIGN.md

Use the sections that apply, in this order, and number them so that they can be referred to:

| Section | Holds |
|---|---|
| Header | Title, status **draft**, date, and "This design follows PLAN.md. If the two disagree, the plan wins." |
| 1. Summary | The solution in a few points. Then two tables: **how the design meets the plan** (requirement, met by, section) and **main decisions** (decision, reason) |
| 2. Architecture | A diagram of the parts and what runs where. What each part is used for |
| 3+. One section per component | What it does, its flow as a diagram, its steps and rules |
| Storage | What is stored where, how it is organized, how long it is kept, what happens if it is lost |
| User interface and API | What the user sees and can do; the endpoints |
| Security | Who may access what, now and when hosted; the threats and the protection against each |
| When something fails | Each likely failure, and what the user or the team sees |
| Tests and evaluation | How each target of the plan is measured, and with which data |
| Files | The planned folder structure, kept small. All code goes in `<project>/src/`. Documents, data and the README stay beside it |
| Infrastructure | What exists, what must change, and when it is needed |
| Build order | Small steps that can each be checked, mapped to the plan's deliverables. Say where the first version is done |
| To confirm | Open questions: how to find the answer, and which step they block |

How to write it:

- **A diagram for every main flow,** not only for the one that answers the user. Loading data, for example, deserves one as much as answering questions. Use Mermaid, with plain words in the boxes, and show the "no" and "failed" paths too.
- **Explain each box** in the text: what goes in, what it does, what comes out, and whether it calls an AI model. Choose names that say what a step really checks.
- **Simple words and short sentences.** Tables for facts, a short example where a rule is hard to picture. Give the reason with each rule that looks odd.
- **Exact where it matters:** real names of services, fields, limits and numbers. Mark starting values that will be tuned.
- **Short data shapes are fine** if they make a rule clearer. Pseudocode and full prompts are not.
- **Don't refer to later documents** or to the conversation.
- **No secrets, personal data or private details.** The repository may be public.

### Points that are easily missed

Check each one that fits the project:

| Topic | Question |
|---|---|
| Running again | What happens if a job runs twice, stops halfway, or two people run it at the same time? |
| Deleting | How do deletions reach every copy? What stops a faulty source from deleting everything? |
| Failed items | Are they tried again, even if the source reports each change only once? |
| Shared resources | Can developers overwrite each other's data or use up a shared limit? |
| Filters | Do shared and general items still show up when someone filters by one name? |
| Secrets | Can they get in through files, user input, logs or images? How is a false alarm corrected? |
| Copies | Does another service keep its own copy of the data, outside the plan's time limit? |
| AI output | What is checked in code before anyone sees it? What if the check fails twice? |
| Long conversations | What is shortened, when, and what must not get lost? |
| Users | Where does the user's identity come from, and can it be faked? |
| Reports | Is the data they need still there when they run? |
| Test data | Can expected answers leak into what the solution uses? |
| Moving to hosting | Which parts change, and which identity gets which rights? |

## 5. Check it before handing over

- Go through the plan line by line: every requirement, target and deliverable is met somewhere, and the table points to the right section.
- Nothing in the design goes beyond the plan or contradicts it. If something does, change the plan first, with the user's agreement, or take it out.
- Diagrams, text and tables say the same thing: same steps, same names, same numbers.
- References between sections are right, and the file structure contains every part that is mentioned.
- Each diagram has valid Mermaid syntax. Check it with a tool if one is available, in a temporary folder outside the repository. Otherwise read it again with care, and say that it wasn't checked.
- Walk through one normal case, one unclear case and one failure from start to finish. If you have to guess what happens next, the design has a gap.
- Every step of the build order can be checked, and needs only what earlier steps provide.

Then tell the user where the file is. Point out the few decisions that matter most, changes to the infrastructure, anything that costs money, and the open questions that block the first steps. Say what you checked and what you didn't.

Suggest a review as the next step. Change the status to **final** only when the user says so.

## Later changes

Users often ask questions about a design while they read it. If an explanation shows that a name is misleading or a step is missing, suggest the change. Once they agree, change the earliest document it affects first: the plan if it is about what is needed, otherwise the design. Then update every place that mentions it, including the diagrams, tests and file structure.
