---
title: "Remedy gives poor or web-only answers"
application: AgenticAI Remedy
doc_type: Troubleshooting
status: Current
last_reviewed: 2026-09-05
sample: true
---

# Remedy gives poor or web-only answers

Remedy searches its own medical documents first, then the web. Each answer says which one it used.

## Every answer comes from the web

The document index is missing or empty.

1. Check the startup log for errors while loading documents.
2. Confirm that the PDFs were included in the deployment. The workflow copies `data/healthcare`, and **a failed copy doesn't stop the deployment**.
3. Redeploy, then ask a question that the documents clearly answer.

## Answers miss new documents

The index is built from files in the image. Add the file to the repository and redeploy.

## Web search fails

DuckDuckGo may be limiting requests. Document answers still work.

## `Unsupported provider`

The provider must be `openai`, `google` or `groq`.

Report any answer that could cause harm to the application owner straight away, whatever the technical cause. Remedy is for education only.
