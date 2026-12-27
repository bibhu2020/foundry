"""The loop: collects each source when it is due, and keeps the scores up to date."""

import asyncio
import logging
import traceback
from datetime import datetime, time, timedelta

from appvitals import reports, scoring, store, views
from appvitals.catalog import get_apps
from appvitals.collect import collect_source
from appvitals.config import TICK_SECONDS
from appvitals.models import Plan
from appvitals.plans import load_plans

log = logging.getLogger("appvitals")

tasks = {}  # source, or "reports" -> its running or last task
last_day = None  # the UTC day of the last tick
reports_started_at = None  # when missing reports were last looked for

REPORT_INTERVAL = timedelta(hours=1)


def latest_slot(schedule: str, now: datetime) -> datetime:
    """The latest scheduled time that isn't in the future."""
    hour = now.replace(minute=0, second=0, microsecond=0)
    if schedule == "hourly":
        return hour
    if schedule == "every 4 hours":
        return hour.replace(hour=now.hour - now.hour % 4)
    today = datetime.combine(now.date(), time.fromisoformat(schedule.removeprefix("daily ")), now.tzinfo)
    return today if today <= now else today - timedelta(days=1)


def is_due(state: dict, plan: Plan, now: datetime) -> bool:
    """Whether a source must be read now. After a break, all sources are due."""
    if state["next_try_at"] and now < datetime.fromisoformat(state["next_try_at"]):
        return False
    if state["forced"] or state["completed_at"] is None:
        return True
    return latest_slot(plan.schedule, now) > datetime.fromisoformat(state["completed_at"])


async def tick(now: datetime) -> None:
    """What happens every minute. Another program may hold the lock: then nothing."""
    global last_day, reports_started_at
    if not await store.take_lock():
        return
    plans = load_plans()
    states = await scoring.read_states()
    for source, plan in plans.items():
        is_running = source in tasks and not tasks[source].done()
        if source in states and not is_running and is_due(states[source], plan, now):
            tasks[source] = asyncio.create_task(collect_and_score(plan, now))

    if last_day != now.date():
        await update_results(list(get_apps()), now)  # deadlines pass without a change at the source
        last_day = now.date()
    else:
        await update_results(scoring.changed_statuses(states, plans, now), now)

    is_writing = "reports" in tasks and not tasks["reports"].done()
    if not is_writing and (reports_started_at is None or now - reports_started_at >= REPORT_INTERVAL):
        reports_started_at = now
        tasks["reports"] = asyncio.create_task(write_reports(now))


async def update_results(app_ids: list[str], now: datetime) -> None:
    """Calculate these applications again, and let the pages read the new results."""
    if app_ids:
        await scoring.update_results(app_ids, now)
        views.clear_cache()


async def collect_and_score(plan: Plan, now: datetime) -> None:
    """One collection in the background."""
    try:
        changed = await collect_source(plan, now)
        await update_results(changed, store.now())
        views.clear_cache()  # data quality has changed in any case
        log.info("%s: %d applications with new data", plan.source, len(changed))
    except Exception as error:  # noqa: BLE001 - one source must never stop the others
        log_error(error)


async def write_reports(now: datetime) -> None:
    """Write missing reports in the background."""
    try:
        await reports.write_due_reports(now)
    except Exception as error:  # noqa: BLE001 - the next hour tries again
        log_error(error)


def log_error(error: Exception) -> None:
    """The type of an error and where it happened. Not its message, because that can hold text of a source."""
    place = "".join(traceback.format_tb(error.__traceback__)[-3:])
    log.error("%s\n%s", type(error).__name__, place)


async def run_loop() -> None:
    """Runs until the program stops."""
    while True:
        try:
            await tick(store.now())
        except Exception as error:  # noqa: BLE001 - for example, the database is down. The next tick tries again
            log_error(error)
        await asyncio.sleep(TICK_SECONDS)


async def stop_tasks() -> None:
    """Cancel the running collections. Their sources are due again after the next start."""
    running = [task for task in tasks.values() if not task.done()]
    for task in running:
        task.cancel()
    await asyncio.gather(*running, return_exceptions=True)
