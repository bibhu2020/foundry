"""Lists stars of 1 and 2, and reported scores. The only program that shows comments of users.

python -m evals.feedback
"""

import asyncio

from appvitals import store
from appvitals.clients import close_all

MOST_STARS = 2


def show_item(item: dict) -> str:
    """One line for stars, several for a reported score."""
    day = item["at"][:10]
    if item["kind"] == "stars":
        return f"{day}  {item['stars']} stars: {item['id']}"
    lines = [f"{day}  {item['app_id']}, {item['score']}: {item['comment']}"]
    if item["copy"]:
        lines.append(f"            value {item['copy']['value']}, rules version {item['copy']['rules_version']}")
        for part in item["copy"].get("parts", []):
            for line in part["lost"]:
                lines.append(f"            -{line['points']}  {line['reason']}")
    return "\n".join(lines)


async def run() -> None:
    """Newest first."""
    items = await store.run_query(store.feedback, store.ALL_ITEMS, {})
    shown = []
    for item in sorted(items, key=lambda item: item["at"], reverse=True):
        if item["kind"] == "wrong_score" or item["stars"] <= MOST_STARS:
            shown.append(show_item(item))
    print("\n".join(shown) if shown else "No feedback that needs a look.")
    await close_all()


if __name__ == "__main__":
    asyncio.run(run())
