"""Ask one question from the command line.

python -m srebuddy.ask "How do I restart a Space?" [--conversation <id>]
"""

import argparse
import asyncio
import uuid

from srebuddy import store
from srebuddy.clients import close_all
from srebuddy.workflow.graph import build_graph


def print_answer(result: dict, conversation_id: str) -> None:
    """Print the answer, its sources and how to go on."""
    print(f"\n{result['answer']}\n")
    for source in result["sources"]:
        label = "" if source.is_active else " (outdated)"
        print(f"[{source.number}] {source.title}{label} - {source.source_type}, {source.document_date} - {source.url}")
    if not result["saved"]:
        print("This answer isn't in your history and can't be rated.")
    print(f"\nOutcome: {result['outcome']}. To go on, add: --conversation {conversation_id}")


async def ask(question: str, conversation_id: str) -> None:
    """Run the workflow. Print its progress, and then the answer."""
    workflow_input = {
        "messages": [("human", question)],
        "user_id": store.local_user_id(),
        "conversation_id": conversation_id,
    }
    result = {}
    try:
        async for mode, event in build_graph().astream(workflow_input, stream_mode=["custom", "updates"]):
            if mode == "custom":
                print(f"{event['text']} ...")
                continue
            for node, changes in event.items():
                result.update(changes or {})
                if node == "save_turn":
                    print_answer(result, conversation_id)  # before compression, which can take a while
    finally:
        await close_all()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="python -m srebuddy.ask")
    parser.add_argument("question")
    parser.add_argument("--conversation", default=str(uuid.uuid4()), help="the ID of an earlier conversation")
    args = parser.parse_args()
    asyncio.run(ask(args.question, args.conversation))
