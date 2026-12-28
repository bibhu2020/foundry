"""Data shapes that several files use: the kinds of records, and collection plans."""

from typing import Literal

from pydantic import BaseModel, ConfigDict
from pydantic import Field as Setting

# The fields of each kind of record after converting. Each record also has "catalog_id"
KINDS = {
    "incident": {"required": ["id", "severity", "title", "created_at"], "optional": ["cause", "mitigated_at"]},
    "slo_day": {"required": ["id", "slo_id", "name", "target", "day", "good", "total"], "optional": []},
    "request": {"required": ["id", "title", "opened_at"], "optional": ["closed_at", "sla_at"]},
    "action_item": {"required": ["id", "title", "severity"], "optional": ["due_at"]},
    "vulnerability": {"required": ["id", "repository", "tool", "title", "severity"], "optional": ["cve", "fix_by"]},
    "web_scan": {"required": ["id", "scanned_on"], "optional": []},
    "other": {"required": ["id", "title"], "optional": ["status", "due_at", "minutes"]},
}
# The items inside a web_scan
WEB_ISSUE = {"required": ["id", "type", "severity", "title", "first_seen"], "optional": []}

# The date without which a record can't be scored. For vulnerabilities, only critical and high ones need it
NEEDED_DATE = {"request": "sla_at", "action_item": "due_at", "vulnerability": "fix_by"}

SOURCE_NAME = r"^[a-z0-9]+$"
SCHEDULE = r"^(hourly|every 4 hours|daily ([01]\d|2[0-3]):[0-5]\d)$"
Kind = Literal["incident", "slo_day", "request", "action_item", "vulnerability", "web_scan", "other"]


class Field(BaseModel):
    """Where one of our fields comes from, and how its value is converted."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    from_: str = Setting(alias="from")  # "from" is a reserved word in Python
    convert: str
    optional: bool = False


class Items(BaseModel):
    """A list inside each record, such as the issues of a web scan."""

    model_config = ConfigDict(extra="forbid")

    records_at: str
    fields: dict[str, Field]


class Plan(BaseModel):
    """A collection plan: what is requested from a source, and what its fields mean."""

    model_config = ConfigDict(extra="forbid")

    source: str = Setting(pattern=SOURCE_NAME)
    version: int
    server: str
    schedule: str = Setting(pattern=SCHEDULE)
    tool: str
    arguments: dict[str, str | int | bool] = {}
    ids_argument: str
    records_at: str
    next_page_at: str
    page_argument: str
    catalog_id_from: str
    match: Literal["exact", "path"]
    duplicate_key: list[str]
    kind: Kind
    fields: dict[str, Field]
    items: Items | None = None
