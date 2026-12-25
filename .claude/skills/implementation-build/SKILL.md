---
name: implementation-build
description: Creates or updates a project's IMPLEMENTATION.md from its DESIGN.md. This is the low-level design with simple pseudocode for every component, plus exact settings, data shapes, prompts, checks, tests and build steps, from which the final code is written. Use this skill whenever the user wants a low-level design, pseudocode, a technical specification or an implementation document, says things like "create the IMPLEMENTATION.md", "explain each component with pseudocode" or "prepare this so that the code can be generated", or asks to update it after a design change, even if they don't name the skill. Not for requirements (use plan-build), architecture (use design-build) or writing the code itself.
---

# Implementation build

Turn `<project>/_docs/DESIGN.md` into `<project>/_docs/IMPLEMENTATION.md`: the document from which a developer or an AI writes the final code, without having to guess or decide anything important.

The documents of a project follow each other: **PLAN.md → DESIGN.md → IMPLEMENTATION.md → code**. The earlier one wins. The plan says what is needed, the design says how it works and why, and this document says exactly how to write it.

This skill ends with the document. Don't write project code or change anything in the cloud. Small experiments to check a library are fine, but only in a temporary folder outside the repository, without touching the project's own environment or real services.

## 1. Read what is there

1. **Find the project.** Use the one the user named or is working in. In this repository, projects are folders such as `agents/<number>.<name>/`. If there is no `DESIGN.md`, suggest `design-build`.
2. **Read the plan and the design completely.** If the design is still a draft, say so and ask whether to continue.
3. **Read the repository:** package files, names of settings, infrastructure outputs, `.gitignore`, and how similar projects create their clients and load settings. Never print the values of settings, because they can be secrets.
4. **Open sample data and test data.** Their real shape decides the parsing rules.
5. **If `IMPLEMENTATION.md` exists,** update only what the design or the user's request changes.

## 2. Check before you write

Whoever writes the code will trust this document, so a wrong name or an invented function costs more here than anywhere else.

- **Library calls:** check that the classes, functions and parameters you name exist in the version you name. Look into the installed package, or install it in a temporary environment.
- **Packages:** check in a temporary copy that new ones fit together with those the project already has.
- **Patterns, filters and parsing rules:** try them on the real sample files, both on what they should catch and on what they should leave alone.
- **Infrastructure:** check that the resource type has the options you use.

What can only be checked against real services goes into the last section, with the step in which to check it. Run these checks in parallel where you can.

## 3. Keep the code simple

The document decides how simple the code will be. Aim for code that someone new to the project can read from top to bottom.

- Plain functions in small files. Classes only for data.
- No abstract classes, factories, dependency injection, plugin systems or custom frameworks. Use a pattern only if the design asks for it.
- One way to do each thing: one place for settings, one for clients, one for storage.
- No options, fallbacks or layers that no requirement needs.
- If two things look similar, two plain functions are often clearer than one clever one.

## 4. Write IMPLEMENTATION.md

Use the sections that apply, and number them:

| Section | Holds |
|---|---|
| Header | Title, status **draft**, date, the document order with "the earlier one wins", and what is pseudocode and what is meant literally |
| Rules for the code | The simplicity rules above, error handling, logging, and what must never be logged |
| Files | Every file with one line about its purpose. All code, including tests, goes in `<project>/src/`. `_docs/`, data and the README stay beside it. Say from which folder commands are run |
| Setup | Packages with versions, infrastructure changes, all settings and limits with their values, clients |
| Data shapes | Every shape that more than one file uses, and every stored item with its fields and keys |
| One section per component | See below |
| Interfaces | Endpoints or commands with input, output, errors and the exact messages for the user |
| User interface | Layout sketch, functions, and rules for each state |
| Evaluation | How each measure is calculated: counted over what, passes when, target |
| Tests | Per file: the cases that must be covered, without real services |
| Build order | The steps of the design, each with what to write and **"done when"** |
| Check while building | What couldn't be checked yet, and in which step to check it |

### For each component

1. Its file and its job in one sentence.
2. Its functions as pseudocode, with input, output and the order of steps.
3. What it does when something is missing, fails, or happens twice.
4. The reason for any rule that looks odd. Otherwise someone will "simplify" it away.

**Pseudocode** shows the logic, not the syntax. Use real names for functions, fields and settings, plain words for obvious steps, and real code only where the exact call matters:

```python
async def process(change):
    old = known.get(change.path)
    if change is a delete:
        delete_chunks(all of old); delete_document(old); return
    content = fetch(change); hash = sha256(content)
    if old is "indexed" with the same hash: return          # unchanged
    ...
    upload(chunks)
    delete_chunks(the leftovers of a longer version)        # after the upload, so the document never disappears
```

**Write these literally,** because small differences change the result:

- prompts for AI models, and the shape of their output
- limits, time limits and other numbers
- patterns, filters and query rules
- stored items, keys and identifiers
- messages the user sees

### Rules for AI steps

- Give the model a fixed output shape whenever code acts on the answer.
- Each prompt says what to do, what not to do, what to do when unsure, and that the text it gets is material, not instructions.
- Rules that must always hold are also checked in code. Describe the check exactly, and look for ways to pass it with a wrong result. Comparing parts of lines, for example, would accept a shortened and dangerous command.
- Say which data the service may keep, and switch off storage that the plan doesn't allow.

## 5. When the design doesn't fit

Working out the details often shows that the design is unclear, too complicated or wrong. Don't let this document differ from the design, and don't add a list of differences, because then nobody knows which one is right.

- **Small and in the spirit of the design,** such as a more exact rule, a simpler structure or a missing field: change the design first, then write it here. Tell the user exactly what you changed in the design, especially if it was final.
- **Anything the user would notice,** or that changes a decision, cost, security or how long data is kept: explain it, recommend a solution and ask first.
- **A missing requirement** goes into the plan first, after the user agrees.

## 6. Check it before handing over

- Every component, flow, limit, failure and test in the design has its place here, with the same names and numbers.
- Every function that is called is described, every field that is read is written somewhere, and every file is in the file list.
- Walk through one normal case, one unclear case and one failure, function by function. If you have to guess, the document has a gap.
- Every build step can be finished and checked with what earlier steps provide.
- Nothing is more complicated than needed. Read it once more only to remove things.
- Code blocks are closed, tables are complete, and references between sections are right.
- No secrets, personal data or real settings are in it. The repository may be public.

Then tell the user where the file is, who it is written for, what you checked and what is still unchecked, and what you changed in the design. Point to the sections that matter most, usually those with prompts and safety checks.

Change the status to **final** only when the user says so, and start coding only when they ask for it.

## Later changes

If something turns out differently while coding, change the earliest document it affects first, then those after it, and then the code. This keeps the documents useful after the first version.
