"""Every endpoint for both roles, every message, and what is refused."""

import asyncio
import logging
from datetime import timedelta

import pytest
from appvitals import api, collect, reports, schedule, store
from appvitals.clients import Usage
from appvitals.facts import read_period
from azure.core.exceptions import ClientAuthenticationError, ServiceRequestError
from fastapi.testclient import TestClient

client = TestClient(api.app, base_url="http://127.0.0.1:8200")  # without starting the loop

PAGES = ("me", "portfolio", "reliability", "compliance", "changes", "quality", "apps/a")
COMMENT = "The score is wrong. Ask mirela@contoso.com about CVE-2099-10001."


@pytest.fixture
def as_security(monkeypatch):
    monkeypatch.setattr(api, "ROLE", "security")


@pytest.fixture
def signed_in(monkeypatch):
    monkeypatch.setattr(store, "local_user_id", lambda: "user-1")


def text_of(answer):
    return answer.json()["text"]


# --- who may ask ---


@pytest.mark.parametrize("headers", [{"host": "evil.example"}, {"origin": "http://127.0.0.1:8200"}])
def test_other_websites_are_refused(filled, headers):
    assert client.get("/api/portfolio", headers=headers).status_code == 403
    assert client.post("/api/apps/a/refresh", json={}, headers=headers).status_code == 403


def test_only_json(filled):
    answer = client.post("/api/apps/a/refresh", content="{}", headers={"content-type": "text/plain"})
    assert answer.status_code == 422


def test_no_description_of_the_api():
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404


# --- pages ---


@pytest.mark.parametrize("page", PAGES)
def test_pages_for_everyone(filled, page):
    answer = client.get(f"/api/{page}")
    assert answer.status_code == 200
    assert "GA-1" not in answer.text
    assert "a-secret-repo" not in answer.text


@pytest.mark.parametrize("page", PAGES)
def test_pages_for_security(filled, as_security, page):
    answer = client.get(f"/api/{page}")
    assert answer.status_code == 200
    assert ("GA-1" in answer.text) == (page in ("compliance", "apps/a"))


def test_me(filled, monkeypatch):
    assert client.get("/api/me").json() == {"role": "everyone", "has_lock": True}
    monkeypatch.setattr(store, "lock_until", None)
    assert client.get("/api/me").json()["has_lock"] is False


@pytest.mark.parametrize(("path", "status"), [("nothing", 404), ("A", 422), ("a_b", 422)])
def test_unknown_app(filled, path, status):
    assert client.get(f"/api/apps/{path}").status_code == status


# --- records ---


def test_record(filled):
    answer = client.get("/api/records/a/web/a.example/shop")  # the ID contains a slash
    assert answer.json()["record"]["id"] == "a.example/shop"


def test_vulnerability_only_for_security(filled, monkeypatch):
    answer = client.get("/api/records/a/governance/GA-1")
    assert (answer.status_code, text_of(answer)) == (403, api.ONLY_SECURITY)
    gone = client.get("/api/records/a/governance/GA-9")
    assert gone.status_code == 403  # nobody learns whether it exists
    monkeypatch.setattr(api, "ROLE", "security")
    assert client.get("/api/records/a/governance/GA-1").json()["record"]["cve"] == "CVE-2099-10001"


def test_record_that_is_gone(filled):
    answer = client.get("/api/records/a/icm/999")
    assert (answer.status_code, text_of(answer)) == (404, api.NOT_KEPT)
    assert client.get("/api/records/x/icm/7").status_code == 404


# --- refreshing ---


@pytest.fixture
def refreshed(filled, monkeypatch):
    """Refreshing succeeds without a source. Shows which applications were calculated."""
    calculated = []

    async def refresh_app(app_id, now):
        return {"icm": "done"}

    async def update_results(app_ids, now):
        calculated.append(app_ids)

    monkeypatch.setattr(collect, "refresh_app", refresh_app)
    monkeypatch.setattr(schedule, "update_results", update_results)
    return calculated


def test_refresh(refreshed):
    assert client.post("/api/apps/a/refresh", json={}).json() == {"icm": "done"}
    assert refreshed == [["a"]]


def test_refresh_refuses(refreshed):
    assert client.post("/api/apps/x/refresh", json={}).status_code == 404
    assert client.post("/api/apps/a/refresh", json={"more": 1}).status_code == 422
    assert client.post("/api/apps/a/refresh").status_code == 422
    assert refreshed == []


def test_refresh_without_the_lock(filled, monkeypatch):
    monkeypatch.setattr(store, "lock_until", None)
    answer = client.post("/api/apps/a/refresh", json={})
    assert (answer.status_code, text_of(answer)) == (409, api.LOCKED)


def test_second_refresh(filled, monkeypatch):
    monkeypatch.setattr(collect, "refreshing", {"a"})
    answer = client.post("/api/apps/a/refresh", json={})
    assert (answer.status_code, text_of(answer)) == (409, api.REFRESHING)


# --- decisions ---


@pytest.fixture
def waiting(filled, clock):
    """The records of icm are gone for "a", and the data waits."""
    clock.time += timedelta(minutes=1)

    async def wait():
        state = await store.read_source_state("icm")
        state["waiting"] = {"collection": "icm_new", "at": clock.time.isoformat(), "had": 1, "empty": 1}
        await store.save_source_state(state)
        snapshot = {"id": "icm_new", "app_id": "a", "source": "icm", "collection": "icm_new", "status": "waiting"}
        snapshot |= {"collected_at": clock.time.isoformat(), "used_from": None, "records": [], "hash": "y", "count": 0}
        await store.save_snapshot(snapshot)

    asyncio.run(wait())


def decide(accept, collection="icm_new", source="icm"):
    return client.post(f"/api/quality/{source}/decision", json={"collection": collection, "accept": accept})


def reliability_of_a():
    return client.get("/api/apps/a").json()["scores"]["reliability"]


def test_accept(waiting):
    before = reliability_of_a()["value"]
    assert decide(True).status_code == 204
    assert reliability_of_a()["value"] > before
    icm = next(source for source in client.get("/api/quality").json()["sources"] if source["name"] == "icm")
    assert (icm["waiting"], icm["rejected"]) == (None, False)


def test_reject(waiting):
    client.get("/api/quality")  # now in the cache
    assert decide(False).status_code == 204
    icm = next(source for source in client.get("/api/quality").json()["sources"] if source["name"] == "icm")
    assert (icm["waiting"], icm["rejected"], icm["stale"]) == (None, True, ["a", "b"])


def test_decide_too_late(waiting):
    answer = decide(True, collection="icm_old")
    assert (answer.status_code, text_of(answer)) == (409, api.NEWER_DATA)
    decide(True)
    assert decide(True).status_code == 409


def test_decide_unknown_source(filled):
    assert decide(True, source="nothing").status_code == 404


# --- wrong scores ---


@pytest.mark.parametrize("score", ["security", "overall"])
def test_wrong_score(filled, signed_in, containers, score):
    body = {"score": score, "comment": COMMENT}
    assert client.post("/api/apps/a/wrong-score", json=body).status_code == 204
    [item] = containers["feedback"].items.values()
    assert item["comment"] == "The score is wrong. Ask [email] about [hidden]."
    assert (item["user_id"], item["kind"], item["app_id"], item["score"]) == ("user-1", "wrong_score", "a", score)
    assert item["copy"]["value"] is not None
    assert item["ttl"] > 390 * 24 * 3600
    assert "GA-1" not in str(item)
    assert "records" not in str(item)


def test_wrong_score_refuses(filled, signed_in, containers):
    for body in (
        {"score": "all", "comment": "x"},
        {"score": "web", "comment": ""},
        {"score": "web", "comment": "x" * 1001},
        {"score": "web", "comment": "x", "user_id": "me"},
    ):
        assert client.post("/api/apps/a/wrong-score", json=body).status_code == 422
    assert client.post("/api/apps/x/wrong-score", json={"score": "web", "comment": "x"}).status_code == 404
    assert containers["feedback"].items == {}


# --- errors ---


@pytest.mark.parametrize(
    ("error", "status", "text"),
    [
        (ServiceRequestError("secret"), 503, api.STORAGE_DOWN),
        (ClientAuthenticationError("secret"), 503, api.NOT_SIGNED_IN),
        (KeyError("secret"), 500, api.UNKNOWN_ERROR),
    ],
)
def test_errors(filled, monkeypatch, caplog, error, status, text):
    async def fail(*_):
        raise error

    monkeypatch.setattr(store, "latest_result", fail)
    with caplog.at_level(logging.INFO):
        answer = client.get("/api/portfolio")
    assert (answer.status_code, text_of(answer)) == (status, text)
    assert "secret" not in caplog.text


# --- starting and stopping ---


def test_starts_the_loop_and_releases_the_lock(filled, monkeypatch):
    done = []

    async def run_loop():
        done.append("started")
        await asyncio.sleep(3600)

    async def close_all():
        done.append("closed")

    monkeypatch.setattr(schedule, "run_loop", run_loop)
    monkeypatch.setattr(api, "close_all", close_all)
    with TestClient(api.app, base_url="http://127.0.0.1:8200") as started:
        started.get("/api/me")
    assert done == ["started", "closed"]
    assert not store.has_lock()


# --- reports ---

REPORT = "/api/reports/2026-W52/weekly_org_v1"


@pytest.fixture
def report(filled, signed_in, clock, monkeypatch):
    """A draft without texts of the AI. Returns its current etag."""

    async def write_texts(period, facts):
        return {"summary": "All is fine.", "cause:a": None, "cause:b": None}, Usage()

    monkeypatch.setattr(reports, "write_texts", write_texts)
    asyncio.run(reports.create_report(read_period("2026-W52"), "Org", clock.time))
    return lambda: client.get(REPORT).json()["etag"]


def test_list_and_open_report(report):
    [listed] = client.get("/api/reports").json()
    assert (listed["id"], listed["status"]) == ("weekly_org_v1", "draft")
    assert "facts" not in listed
    shown = client.get(REPORT)
    assert shown.json()["stars"] is None
    assert "GA-1" not in shown.text
    assert "a-secret-repo" not in shown.text


@pytest.mark.parametrize(
    ("path", "status"),
    [
        ("2026-W52/weekly_org_v9", 404),
        ("2026-52x/weekly_org_v1", 422),
        ("2026-W52/daily_org_v1", 422),
        ("2026-W52/weekly_org", 422),
    ],
)
def test_unknown_report(report, path, status):
    assert client.get(f"/api/reports/{path}").status_code == status


def test_review(report):
    saved = client.post(f"{REPORT}/texts", json={"etag": report(), "texts": {"summary": "Better."}})
    assert saved.json()["texts"][0]["text"] == "Better."
    approved = client.post(f"{REPORT}/approve", json={"etag": saved.json()["etag"]}).json()
    assert approved["status"] == "approved"
    again = client.post(f"{REPORT}/approve", json={"etag": approved["etag"]})
    assert (again.status_code, text_of(again)) == (409, "This isn't possible, because the report is approved.")
    assert client.post(f"{REPORT}/stars", json={"stars": 4}).status_code == 204
    assert client.post(f"{REPORT}/stars", json={"stars": 2}).status_code == 204
    assert client.get(REPORT).json()["stars"] == 2
    withdrawn = client.post(f"{REPORT}/withdraw", json={"etag": approved["etag"], "reason": "A mistake"}).json()
    assert withdrawn["withdrawn_reason"] == "A mistake"
    corrected = client.post(f"{REPORT}/correct", json={}).json()
    assert (corrected["id"], corrected["status"]) == ("weekly_org_v2", "draft")
    assert [item["status"] for item in client.get("/api/reports").json()] == ["draft", "withdrawn"]


def test_report_messages(report):
    old = report()
    wrong = client.post(f"{REPORT}/texts", json={"etag": old, "texts": {"summary": "12345 incidents"}})
    assert (wrong.status_code, text_of(wrong)) == (422, "Summary: The number 12345 is not in the facts.")
    client.post(f"{REPORT}/texts", json={"etag": old, "texts": {"summary": "Better."}})
    changed = client.post(f"{REPORT}/approve", json={"etag": old})
    assert (changed.status_code, text_of(changed)) == (409, api.REPORT_CHANGED)
    stars = client.post(f"{REPORT}/stars", json={"stars": 5})
    assert (stars.status_code, text_of(stars)) == (409, "This isn't possible, because the report is draft.")


def test_report_refuses(report):
    etag = report()
    for action, body in (
        ("texts", {"etag": etag, "texts": {}, "facts": {}}),  # figures can't be changed
        ("approve", {}),
        ("withdraw", {"etag": etag, "reason": ""}),
        ("withdraw", {"etag": etag, "reason": "x" * 501}),
        ("stars", {"stars": 6}),
        ("stars", {"stars": 0}),
        ("correct", {"etag": etag}),
    ):
        assert client.post(f"{REPORT}/{action}", json=body).status_code == 422


def test_replaced_reports_are_not_listed(report, containers):
    containers["reports"].items["2026-W52", "weekly_org_v1"]["status"] = "replaced"
    assert client.get("/api/reports").json() == []
