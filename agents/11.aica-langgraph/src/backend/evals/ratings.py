"""Lists the ratings of 1 or 2 stars, so that developers can add useful cases to the test set.

python -m evals.ratings
"""

import asyncio

from aica import store
from aica.clients import close_all

LOW = 2  # stars


def describe(rating: dict) -> str:
    """One rating, as text. Question and answer were masked before they were saved."""
    title = f"{rating['stars']} of 5 stars, {rating['rated_at'][:10]}"
    if rating["kind"] == "report":
        return f"{title}: report for {rating['target']}"
    lines = [f"{title}: chat answer", f"  Question: {rating['question']}", f"  Answer: {rating['answer']}"]
    lines.append(f"  Conversations: {', '.join(rating['conversation_keys']) or 'none'}")
    return "\n".join(lines)


async def main() -> None:
    """Print the low ratings of all users, newest first."""
    try:
        found = await store.list_low_ratings(LOW)
    finally:
        await close_all()
    for rating in found:
        print(describe(rating) + "\n")
    print(f"{len(found)} ratings with 1 or {LOW} stars")


if __name__ == "__main__":
    asyncio.run(main())
