---
title: "Service URLs and ports"
application: All
doc_type: Reference
status: Current
last_reviewed: 2026-11-20
sample: true
---

# Service URLs and ports

## Public URLs

| App | URL | Port |
|---|---|---|
| Meridian | https://mishrabp-meridian.hf.space | 7860 |
| StockAdvisor | https://mishrabp-stockadvisor.hf.space | 7860 |
| JobSearch | https://mishrabp-jobsearch.hf.space | 7860 |
| News | https://mishrabp-news.hf.space | 7860 |
| Remedy | https://mishrabp-remedy.hf.space | 7860 |
| Options trader | https://mishrabp-options.hf.space | 5050 |

## Ports inside the Meridian container

| Service | Port |
|---|---|
| nginx (public) | 7860 |
| API gateway | 3000 |
| Auth | 3001 |
| Blog | 3002 |
| Media | 3003 |
| Text to speech | 5050 |

## Ports inside the JobSearch container

| Service | Port |
|---|---|
| Gateway (public) | 7860 |
| Agents (local only) | 8000 |

## Northwind

| Service | Port |
|---|---|
| API gateway | 3001 |
| Northwind API | 3002 |
| OAuth app | 3004 |
| Vue front end | 3011 |
| Azure API | 3021 |
| Weather API (gRPC) | 3022 |

Port 3001 means the auth service in Meridian but the API gateway in Northwind. Say which app you mean when you share a port number.
