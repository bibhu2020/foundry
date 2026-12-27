"""The service catalog: which applications there are, and their IDs in each source."""

import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import yaml

from appvitals.config import DATA_DIR, SOURCES

APP_ID = re.compile(r"^[a-z0-9-]+$")
CAN_BE_NONE = ("slo", "web")

MISSING = "The catalog is wrong: {app}: {field} is missing."
DOUBLE = 'The catalog is wrong: the {source} ID "{id}" belongs to {first} and {second}.'
NONE_NOT_ALLOWED = 'The catalog is wrong: {app}: "none" is allowed only for slo and web.'


class CatalogError(Exception):
    """The catalog can't be used. The message says what is wrong."""


@dataclass
class App:
    """One application."""

    id: str
    name: str
    organization: str
    team: str
    tier: int
    source_ids: dict[str, list[str] | None]  # None: the source doesn't apply


@cache
def get_apps() -> dict[str, App]:
    """The applications of our catalog. The file is read once."""
    return load_catalog(DATA_DIR / "catalog.yaml")


def load_catalog(path: Path) -> dict[str, App]:
    """All applications by ID. Raises CatalogError if something is missing or an ID appears twice."""
    entries = yaml.safe_load(path.read_text(encoding="utf-8"))
    apps = {}
    for position, entry in enumerate(entries, start=1):
        app = read_app(entry, position)
        if app.id in apps:
            raise CatalogError(DOUBLE.format(source="application", id=app.id, first=apps[app.id].name, second=app.name))
        apps[app.id] = app
    check_double_ids(apps)
    return apps


def read_app(entry: dict, position: int) -> App:
    """One entry of the file, checked."""
    app_id = entry.get("id")
    if not app_id or not APP_ID.match(str(app_id)):
        raise CatalogError(MISSING.format(app=f"entry {position}", field="id"))
    for field in ("name", "organization", "team", "tier", "source_ids"):
        if entry.get(field) is None:
            raise CatalogError(MISSING.format(app=app_id, field=field))

    source_ids = {}
    for source in [*SOURCES, *entry["source_ids"]]:  # also those that aren't among the first six
        source_ids[source] = read_source_ids(app_id, source, entry["source_ids"].get(source))
    return App(app_id, entry["name"], entry["organization"], entry["team"], entry["tier"], source_ids)


def read_source_ids(app_id: str, source: str, value: list | str | None) -> list[str] | None:
    """The IDs of an application in one source, or None if the source doesn't apply."""
    if value == "none":
        if source in CAN_BE_NONE:
            return None
        raise CatalogError(NONE_NOT_ALLOWED.format(app=app_id))
    if not isinstance(value, list) or not value or not all(value):
        raise CatalogError(MISSING.format(app=app_id, field=source))
    return [str(item) for item in value]


def check_double_ids(apps: dict[str, App]) -> None:
    """An ID of a source belongs to one application only, whatever its upper and lower case."""
    owners = {}
    for app in apps.values():
        for source, ids in app.source_ids.items():
            for source_id in ids or []:
                key = (source, source_id.lower())
                if key in owners:
                    raise CatalogError(DOUBLE.format(source=source, id=source_id, first=owners[key], second=app.id))
                owners[key] = app.id


def find_app(apps: dict[str, App], source: str, catalog_id: str, match: str) -> str | None:
    """The application that a record belongs to. With match="path", the longest path that fits wins."""
    wanted = catalog_id.lower()
    best_app = None
    best_length = 0
    for app in apps.values():
        for source_id in app.source_ids.get(source) or []:
            own = source_id.lower()
            fits = wanted == own or (match == "path" and wanted.startswith(own + "\\"))
            if fits and len(own) > best_length:
                best_app = app.id
                best_length = len(own)
    return best_app
