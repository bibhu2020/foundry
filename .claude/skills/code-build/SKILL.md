---
name: code-build
description: Writes simple, easy-to-read working code for a project from its IMPLEMENTATION.md, one build step at a time, with tests, and checks each step against its "done when" before going on. Use this skill whenever the user wants to start or continue coding a project that has an IMPLEMENTATION.md, says things like "generate the code", "build step 1", "implement it", "start coding" or "continue with the next step", or asks to bring the code in line with a changed IMPLEMENTATION.md, even if they don't name the skill. Not for writing the documents (use plan-build, design-build or implementation-build), and not for small code changes in projects without an IMPLEMENTATION.md.
---

# Code build

Read `<project>/_docs/IMPLEMENTATION.md` and generate the code from it, step by step. Show that each step works.

**`IMPLEMENTATION.md` decides what to write:** the files, functions, data shapes, settings, prompts, tests and build order. Read it from the file each time, not from memory, because it may have changed. Everything it describes for a step gets written, and nothing it doesn't describe gets added, apart from small helpers that keep the code readable.

The documents of a project follow each other: **PLAN.md → DESIGN.md → IMPLEMENTATION.md → code**. The decisions have been made there. The job now is to turn them into simple, working code, not to design again.

## 1. Before the first line

1. **Find the project.** Use the one the user named or is working in. In this repository, projects are folders such as `agents/<number>.<name>/`. If there is no `IMPLEMENTATION.md`, suggest `implementation-build`.
2. **Check the status of all three documents.** If one is still a draft, say so and ask before you start, because the code would have to change with it.
3. **Read `IMPLEMENTATION.md` completely,** and the parts of the plan and design that the current step needs. The reasons there explain rules that look odd.
4. **Look at the repository:** the Git branch, uncommitted changes, existing code, package files, and which build steps are already done. Never overwrite work you didn't create without looking at it and asking.
5. **Choose the step.** Do what the user asked for: one step, several, or all. If they didn't say, take the first unfinished step.

Tell the user in one or two lines which step you are starting and what will exist at the end.

## 2. For each build step

1. **List** the files, tests and "done when" of this step.
2. **Write the code** for this step only. Don't prepare for later steps.
3. **Write its tests,** covering every case that the document lists for these files.
4. **Run** the tests, the linter and the real check from "done when".
5. **Fix** what fails, and find the cause first. Never weaken a test, skip it, catch an error to hide it, or change a target to get a pass.
6. **Compare** the code with the document once more: names, limits, prompts, messages and order of steps. Then do the simplicity check in section 4.
7. **Report** (see section 7), then go on to the next step if the user asked for more than one.

Don't start a step while the one before it doesn't meet its "done when". Errors in an early step are much harder to find later.

## 3. How to write the code

- **All code goes in `<project>/src/`,** including tests and the frontend. `_docs/`, data, the README and `.gitignore` stay in the project folder. Shared files, such as the root package file or the infrastructure folder, stay where they are. If the document's file list puts code somewhere else, point it out and correct the document first.
- **Follow the document exactly** where it is literal: prompts, settings, limits, patterns, stored items, keys and messages. Copy them. Don't improve the wording.
- **Pseudocode shows the logic.** Keep its names and order, and write it in the normal style of the language and the repository.
- **Keep it simple.** Section 4 says what that means. It applies to every file, including tests.
- **Check real library calls.** If you aren't sure that a function or parameter exists, look into the installed version or its documentation. Don't guess.
- **Comments explain why,** not what. A short docstring on each function is enough.
- **Use the project's own tools** for packages, formatting and tests. Add only the packages that the document lists.
- **No secrets** in code, tests, logs or output. Read settings from where the document says, and never print their values.
- Tests don't use real services unless the document says so.

## 4. Simple code, no complex design patterns

The developers who take over this code must understand it easily. Write for someone who knows the language but is new to the project: they should be able to read a file once, from top to bottom, and explain what it does. When short or clever code competes with clear code, choose clear.

**Do**

- Write plain functions that do one thing, with names that say what they do. Use a class only to hold data, or where a library requires one.
- Let the main function of a file read like the steps in the document, in the same order.
- Write one step per line. Give intermediate results a name.
- Use a normal `for` loop and `if` when a one-line expression needs a second look.
- Return early instead of nesting deeply. More than two or three levels means the function should be split.
- Use the library's normal, documented way before writing your own.
- Repeat two or three similar lines rather than building something general for them.

**Don't use**

- abstract classes, inheritance between your own classes, factories, registries, dependency injection, plugin systems, event buses, or repository and service layers
- custom decorators, metaclasses, or functions that build other functions
- wrappers that only pass a call on, or settings and parameters that nothing uses yet
- nested or multi-condition comprehensions, chained conditional expressions, or dense regular expressions without a comment that shows an example

If a framework needs one of these, such as a route decorator in a web framework, use it in its simplest form.

**Example**

```python
# Hard to read
return [s for p in parts for s in ([p] if size(p) <= limit else cut(p))]

# Easy to read
pieces = []
for part in parts:
    if size(part) <= limit:
        pieces.append(part)
    else:
        pieces.extend(cut(part))
return pieces
```

**Check before you report a step.** Read each new file again as that new developer. Simplify whatever you would have to explain, then run the tests again. Simple never means leaving out a rule, a safety check or a test from the document.

If the document itself asks for a complex pattern, or a part can't be written simply, say so and suggest a simpler way before you write it.

## 5. When the document doesn't work

While coding you will find mistakes in the documents. Don't work around them silently, because then the code and the documents tell different stories.

- **A small technical detail,** such as a renamed parameter or a missing import: write correct code, correct `IMPLEMENTATION.md`, and mention it in the report.
- **A rule, limit, prompt, safety check or anything the user would notice:** stop, explain the problem in plain words, recommend a solution, and ask. Then change the earliest document it affects first, those after it, and finally the code.
- **An open point listed under "check while building":** check it in the step it belongs to, and write the result into the document.
- **The result misses a target:** say so with the numbers, show the main causes, and suggest what to change. The target stays.

## 6. Ask first

Writing code, tests and local files in the project is what the user asked for. These need their clear agreement each time, unless they have already given it for exactly this:

- creating, changing or deleting anything in the cloud, such as `azd provision` or `terraform apply`. Show the preview first, and say what it costs, if anything
- loading, changing or deleting data that others share
- anything that costs noticeable money, such as a large evaluation with paid models. Give a rough size first
- committing, pushing or opening a pull request
- deleting files that you didn't create in this work

Real services may be used for the checks in "done when", within these limits. Clean up test data that you created there.

## 7. Report after each step

Keep it short and honest:

- what works now, and the command to try it
- each "done when" condition with its result: met, not met or not checked, with the reason
- the test result as it really was, including failures
- what differs from the document, and which documents you changed
- what the user has to decide or do next

Say "done" only if everything in "done when" was checked and met. Code that was written but not run is "written, not tested".

## 8. After the last step

1. Run all tests and the full evaluation, and compare the results with the targets in the plan.
2. Follow the README from the start, as a new person would, and correct it where it doesn't work.
3. Go through the deliverables of the plan, and say for each whether it exists and works.
4. Remove temporary files, unused code and unused packages that you added.
5. List what is still open, and suggest the next step, such as a code review or a commit.

## If only the document changed

Compare the changed parts of `IMPLEMENTATION.md` with the code, change only what they affect, update the tests, and run everything that depends on it. Don't regenerate files that are still right, because that can undo fixes made since.
