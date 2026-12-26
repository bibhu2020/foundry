---
title: "Meridian MCP endpoint errors"
application: Meridian
doc_type: Troubleshooting
status: Current
last_reviewed: 2026-10-12
sample: true
---

# Meridian MCP endpoint errors

Agents reach Meridian at `https://mishrabp-meridian.hf.space/api/mcp`. Some older notes give a `mishrabp-myblogs` address. Use the one here.

## Quick test

```bash
curl -s -X POST https://mishrabp-meridian.hf.space/api/mcp \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $MCP_API_KEY" \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"sre-check","version":"1.0"}}}'
```

A healthy server returns `serverInfo` with the name `meridian-mcp`.

## Problems

| Result | Cause |
|---|---|
| 401 | Wrong or missing `MCP_API_KEY` |
| 404 | Wrong path; it must include `/api/mcp` |
| 502 | API gateway is down, see `502-bad-gateway.md` |
| Works with **no** key | `MCP_API_KEY` isn't set on the server |

The last case is a **security incident**. Without the key the server accepts every request, including publishing. Set the key, restart, and review recent posts and guest accounts.
