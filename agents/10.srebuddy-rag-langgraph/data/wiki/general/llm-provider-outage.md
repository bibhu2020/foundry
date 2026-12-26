---
title: "LLM provider outage or rate limit"
application: All
doc_type: Troubleshooting
status: Current
last_reviewed: 2026-10-21
sample: true
---

# LLM provider outage or rate limit

## Symptoms

- HTTP 429 or 529 from a provider in agent logs
- Generation or agent steps that take several minutes, then fail
- Several apps failing at the same time

## Fallback order by app

| App | First | Then |
|---|---|---|
| StockAdvisor agents | Anthropic | OpenAI, then Gemini |
| JobSearch search workflow | Google | OpenRouter |
| JobSearch document generation | OpenAI | Gemini |
| News digest | OpenRouter | None |

## What to do

1. Check the provider's status page.
2. Find out whether the fallback worked. In StockAdvisor, look for the next provider's name in the run log.
3. If all providers fail, check for an expired key or an exhausted budget. A real outage across three providers is unlikely.
4. **News digest has no fallback.** If OpenRouter is down, wait and re-run the workflow. Yesterday's digest stays online.
5. For JobSearch, switch with `AI_PRIMARY_PROVIDER` and `AI_FALLBACK_PROVIDER`, then restart.

Expect different wording and scores after a fallback. That isn't a fault by itself.
