"""The lead score and the consent rule."""

from dataclasses import replace

from aica.catalog import KNOWN_NAMES
from aica.masking import replace_name
from aica.models import Labels, Message

POINTS = {
    "asks_price": 20,
    "compares_competitor": 15,
    "names_quantity": 20,
    "names_date": 20,
    "asks_sales_contact": 25,
}


def score(signals: list[str]) -> int:
    """From 0 to 100. A signal that is listed twice counts once."""
    return sum(POINTS[signal] for signal in set(signals))


def read_company(buying: dict | None) -> str:
    """The customer's company. Empty if the model named none, or a known vendor or competitor by mistake."""
    if not buying or buying["company"].lower() in KNOWN_NAMES:
        return ""
    return buying["company"].strip()


def hide_missed_company(messages: list[Message], buying: dict | None, may_contact: bool) -> list[Message]:
    """Without consent, remove a company that masking has missed and the model has found."""
    company = read_company(buying)
    if may_contact or not company:
        return messages
    return [replace(message, text=replace_name(message.text, company, "[COMPANY]")) for message in messages]


def apply_consent(labels: Labels, may_contact: bool, companies: list[str]) -> None:
    """Keep company and score only with consent, and replace company names in all texts of the labels.

    Reports and the chat are built from these texts. `companies` holds the names that masking has found. It is empty
    without consent, because masking has replaced them already.
    """
    names = list(companies)
    buying = labels["buying"]
    if buying:
        company = read_company(buying)
        if company:
            names.append(company)
        buying["company"] = company if company and may_contact else None
        buying["score"] = score(buying["signals"]) if may_contact else None

    for name in sorted(names, key=len, reverse=True):  # "Fabrikam Robotics" before "Fabrikam"
        labels["summary"] = replace_name(labels["summary"], name, "[COMPANY]")
        for item in labels["feedback"]:
            item["text"] = replace_name(item["text"], name, "[COMPANY]")
        if labels["answers"]:
            for item in labels["answers"]["unsupported"]:
                item["claim"] = replace_name(item["claim"], name, "[COMPANY]")
            for item in labels["answers"]["missing_topics"]:
                item["topic"] = replace_name(item["topic"], name, "[COMPANY]")
