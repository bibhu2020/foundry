"""The consent rule. Step 6 adds the lead score and the company field."""

from aica.masking import replace_name
from aica.models import Labels


def apply_consent(labels: Labels, companies: list[str]) -> None:
    """Replace company names in the texts of the labels, because reports and the chat are built from them.

    `companies` is empty without consent: masking has replaced the names already.
    """
    for company in companies:
        labels["summary"] = replace_name(labels["summary"], company, "[COMPANY]")
