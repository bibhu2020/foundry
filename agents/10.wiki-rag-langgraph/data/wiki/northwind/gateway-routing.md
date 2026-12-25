---
title: "Northwind gateway routing problems"
application: Northwind
doc_type: Troubleshooting
status: Current
last_reviewed: 2026-08-27
sample: true
---

# Northwind gateway routing problems

The gateway uses `service-map.json` to choose a backend from the request path.

| Path starts with | Goes to |
|---|---|
| `/proxy/customers` | Customer service |
| `/oauth` | OAuth service |
| `/weather` | Weather service |
| Anything else | `default`, the Northwind API |

## Wrong backend answers

An unknown path goes to `default`, so a typing mistake gives a 404 from the Northwind API, not from the gateway. Compare the path with the table.

## `getaddrinfo ENOTFOUND`

The address in the map doesn't exist in this environment. This often happens when a local address is deployed to the cluster.

## The change had no effect

The map is part of the image. Build and deploy the gateway again. A restart isn't enough.

All gateway routes start with `/api`. A request without it gets a 404.
