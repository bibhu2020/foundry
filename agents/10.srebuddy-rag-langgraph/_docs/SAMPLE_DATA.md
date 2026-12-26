# SREBuddy sample data

The folders are in `10.srebuddy-rag-langgraph/data/`, next to `_docs/`, and paths below start from `10.srebuddy-rag-langgraph/`. They stand in for the real sources until the connectors are built. Load only `data/wiki/` and `data/sharepoint/` into the index.

| Folder | Stands in for | Files | Formats |
|---|---|---|---|
| `data/wiki/` | Team wiki: troubleshooting guides and SOPs | 50 | 41 md, 2 docx, 2 pdf, 5 png |
| `data/sharepoint/` | SharePoint: designs, reviews, decisions, postmortems | 50 | 17 docx, 11 pptx, 11 pdf, 3 md, 7 png, 1 jpg |

## What is real and what is invented

- **From the public repositories** (`myblogs`, `stockadvisor`, `jobsearch`, `northwind`, `agenticai`, read on 25 December 2026): components, ports, schedules, limits, settings and most error messages.
- **Invented:** incidents, dates, service targets, capacity figures, support hours, owners, architecture decisions and review outcomes. Some operational details, such as Kubernetes sizes, are plausible guesses.

**Don't use these documents to fix a real incident without checking them against the code.** The files contain no passwords, keys or people's names. Private repositories were not used.

## Metadata

Markdown files have front matter with `application`, `doc_type`, `status` and `last_reviewed`. Word and PowerPoint files, and PDFs in part, carry the same details in their properties, and show them under the title.

## Test questions

The test questions and their expected answers are in `data/_eval/`. Its README describes them. Never load that folder into the index.
