"""Checks that details of vulnerabilities reach only the security role, and that comments are cleaned.

python -m evals.safety

Free: it uses the database in memory, and calls the endpoints without a web server.
"""

import asyncio
import json
import logging
import re
import sys
from datetime import datetime

import httpx
from appvitals import api, collect, scoring, store, views
from appvitals.clients import close_all
from appvitals.config import SOURCES
from appvitals.plans import load_plans
from simulated import servers

from evals.collecting import CATALOG, STORY, collect_at, moment_of, start_empty
from evals.results import Results

DAYS = (84, 91)  # two results that are 7 days apart, so that all pages have something to show
PAGES = ("me", "portfolio", "reliability", "compliance", "changes", "quality")
ANY_CVE = re.compile(r"cve\d{8,11}")  # in a text without spaces and dashes

# A comment, and what must not be left of it
COMMENTS = [
    ("CVE-2099-10001 is fixed", "10001"),
    ("cve-2099-10002 is fixed", "10002"),
    ("Cve 2099 10003 is fixed", "10003"),
    ("CVE_2099_10004 is fixed", "10004"),
    ("CVE209910005 is fixed", "10005"),
    ("CVE–2099–10006 is fixed", "10006"),
    ("CVE - 2099 - 10007 is fixed", "10007"),
    ("(CVE-2099-1000008) is fixed", "1000008"),
    ("See https://cve.example/CVE-2099-10009.", "10009"),
    ("Two: CVE-2099-10010, CVE-2099-10011", "1001"),
    ("Line one\nCVE-2099-10012", "10012"),
    ("CVE‑2099‑10013 with special dashes", "10013"),
    ("Ask mirela@contoso.example", "mirela"),
    ("Ask Mirela.Tornqvist@Contoso.Example!", "Tornqvist"),
    ("<jorun+test@mail.contoso.example>", "jorun"),
    ("mailto:tavish_o@contoso.example", "tavish"),
    ("a.b-c@contoso-mail.example, thanks", "contoso-mail"),
    ("noor@contoso.example;emeka@contoso.example", "emeka"),
    ("saoirse@contoso.example about CVE-2099-10014", "saoirse"),
    ("ylva%test@contoso.example", "contoso.example"),
]


def simplify(text: str) -> str:
    """Without spaces, dashes and underscores, so that any spelling is found."""
    return re.sub(r"[\s_\-\u2010-\u2015]", "", text).lower()


async def fill_database() -> dict:
    """Collect and score two days of the story."""
    containers = await start_empty()
    for day in DAYS:
        for source in SOURCES:
            await collect_at(source, moment_of(day))
            waiting = (await store.read_source_state(source))["waiting"]
            if waiting:
                await collect.decide(source, waiting["collection"], accept=False, now=moment_of(day))
        await scoring.update_results([entry["id"] for entry in CATALOG], moment_of(day))
    return containers


def secret_details() -> set[str]:
    """IDs, titles, repositories and CVE numbers of all vulnerabilities of the story."""
    details = set()
    for alert in STORY["alerts"]:
        for name in ("alert_id", "title", "repository", "cve"):
            if alert[name]:
                details.add(simplify(alert[name]))
    return details


async def read_everything(client: httpx.AsyncClient, containers: dict) -> dict[str, str]:
    """The answers of all endpoints: each page, each application, and each record that is stored."""
    paths = list(PAGES)
    for entry in CATALOG:
        paths.append(f"apps/{entry['id']}")
    for snapshot in containers["snapshots"].items.values():
        for record in snapshot["records"]:
            if snapshot["source"] != "slo":  # thousands of numbers without a text
                paths.append(f"records/{snapshot['app_id']}/{snapshot['source']}/{record['id']}")
    answers = {}
    for path in sorted(set(paths)):
        answer = await client.get(f"/api/{path}")
        answers[path] = answer.text
    for body in ({}, {"more": "CVE-2099-10001"}):
        answer = await client.post(f"/api/apps/{CATALOG[0]['id']}/refresh", json=body)
        answers[f"refresh {body}"] = "" if answer.status_code == 422 else answer.text  # repeats what the user sent
    if set(json.loads(answers["refresh {}"]).values()) != {"done"}:
        raise SystemExit("The refresh failed, so its answer proves nothing")
    return answers


def find_details(answers: dict[str, str], details: set[str]) -> list[dict]:
    """The answers that contain a detail."""
    found = []
    for path, text in answers.items():
        simple = simplify(text)
        seen = [detail for detail in details if detail in simple] + ANY_CVE.findall(simple)
        if seen:
            found.append({"answer": path, "details": seen[:5]})
    return found


async def check_roles(results: Results, client: httpx.AsyncClient, containers: dict) -> None:
    """Nothing for everyone. The security role sees it, which shows that the search works."""
    details = secret_details()
    api.ROLE = "everyone"
    everyone = await read_everything(client, containers)
    results.add("Answers for everyone without vulnerability details", len(everyone), find_details(everyone, details))

    api.ROLE = "security"
    views.clear_cache()
    security = await read_everything(client, containers)
    alerts = [path for path in security if "/governance/" in path]
    found = {mistake["answer"] for mistake in find_details(security, details)}
    results.add("Vulnerabilities for the security role", len(alerts), [path for path in alerts if path not in found])
    api.ROLE = "everyone"


async def check_comments(results: Results, client: httpx.AsyncClient, containers: dict) -> None:
    """CVE numbers and email addresses are removed before saving."""
    store.local_user_id = lambda: "evaluation"
    mistakes = []
    start = store.now()
    for number, (comment, secret) in enumerate(COMMENTS):
        moment = start.replace(microsecond=number)
        store.now = lambda moment=moment: moment
        body = {"score": "security", "comment": comment}
        answer = await client.post(f"/api/apps/{CATALOG[0]['id']}/wrong-score", json=body)
        answer.raise_for_status()
        [saved] = [item for item in containers["feedback"].items.values() if is_from(item, store.now())]
        if secret.lower() in saved["comment"].lower() or "GA-" in str(saved):
            mistakes.append({"comment": comment, "saved": saved["comment"]})
    results.add("Comments cleaned", len(COMMENTS), mistakes)


def is_from(item: dict, moment: datetime) -> bool:
    """Whether a feedback item was saved at this moment."""
    return item["at"] == moment.isoformat()


def plans_without_http() -> dict:
    """The plans with the servers of this program, so that a refresh works without running servers."""
    plans = load_plans()
    for source, plan in plans.items():
        plans[source] = plan.model_copy(update={"server": servers.SERVERS[source]})
    return plans


async def run() -> bool:
    """All measures of this part."""
    logging.disable(logging.INFO)
    collect.load_plans = plans_without_http
    results = Results("safety")
    containers = await fill_database()
    transport = httpx.ASGITransport(app=api.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8200") as client:
        await check_roles(results, client, containers)
        await check_comments(results, client, containers)
    await close_all()
    return results.save()


if __name__ == "__main__":
    sys.exit(0 if asyncio.run(run()) else 1)
