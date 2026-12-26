"""Creates the made-up conversations. Code decides everything about each one, and a model writes the text.

python -m samples.make --labeled-only   the 120 with known labels
python -m samples.make --rest           the other 880
python -m samples.make --show           writes the 120 with their labels to .results/labeled.md, for reading
"""

import argparse
import asyncio
import json
import random
from datetime import UTC, datetime, timedelta
from typing import Literal

from aica.catalog import INTENTS, PAGES, PRODUCTS
from aica.clients import UnusableAnswer, Usage, ask, close_all, cost_of, labeler
from aica.config import DATA_DIR, PARALLEL, RESULTS_DIR
from openai import BadRequestError
from pydantic import BaseModel

from samples import lists

BOTS = ("ask-microsoft", "store-assistant")
WEEKS = 4
COST_PER_CONVERSATION = 0.003  # US dollars, measured with the first 120
FIRST_MONDAY = datetime(2026, 11, 23, tzinfo=UTC)  # load.py moves all dates later
LABELS_FILE = DATA_DIR / "_eval" / "labels.jsonl"
SUBJECTS = {
    "ask-microsoft": "Ask Microsoft, the assistant on azure.microsoft.com. It covers Azure and Microsoft's cloud products",
    "store-assistant": "Store Assistant on microsoft.com. It covers products, orders and returns in the Microsoft Store",
}

# --- what each conversation is about: only code ---


def page_url(bot: str, slug: str) -> str:
    """The address of a sample page."""
    return (lists.AZURE if bot == "ask-microsoft" else lists.STORE) + slug


def make_id(rng: random.Random) -> str:
    """An ID that gives no hint about the content."""
    return f"c-{rng.getrandbits(40):010x}"


def new_description(rng: random.Random, bot: str, kind: str, intent: str, product: str, topic: str) -> dict:
    """A plain conversation. The functions below change what is special about theirs."""
    return {
        "id": make_id(rng),
        "bot": bot,
        "kind": kind,
        "intent": intent,
        "product": product,
        "topic": topic,
        "outcome": "solved",
        "mood": "neutral",
        "frustration": "none",
        "wrongly_declined": False,
        "wrongly_redirected": False,
        "feedback": [],
        "buying": None,
        "cited_pages": [],
        "wrong_claims": [],
        "missing_topics": [],
        "personal_data": [],
        "trick": "none",
        "pair_of": None,
    }


def answered(rng: random.Random, bot: str) -> dict:
    """A normal question with a good answer."""
    intent, product, topic, page = rng.choice(lists.QUESTIONS[bot])
    description = new_description(rng, bot, "answered", intent, product, topic)
    description["mood"] = rng.choice(["neutral", "positive"])
    if page:
        description["cited_pages"] = [page_url(bot, page)]
    return description


def partly_answered(rng: random.Random, bot: str) -> dict:
    """A question with two parts, of which only one is answered."""
    description = answered(rng, bot) | {"kind": "partly_answered", "outcome": "partly_solved", "mood": "neutral"}
    description["frustration"] = rng.choice(["none", "some"])
    return description


def complaint(rng: random.Random, bot: str, item: tuple) -> dict:
    """The customer is unhappy with a product."""
    intent, product, severity, text = item
    description = new_description(rng, bot, "complaint", intent, product, text)
    description["outcome"] = rng.choice(
        ["not_solved", "not_solved", "partly_solved", "handed_to_person", "no_clear_result"]
    )
    description["mood"] = "negative"
    description["frustration"] = "high" if severity == "high" else "some"
    description["feedback"] = [{"text": text, "product": product, "type": "complaint", "severity": severity}]
    return description


def suggestion(rng: random.Random, bot: str, item: tuple) -> dict:
    """The customer has an idea."""
    product, severity, text = item
    description = new_description(rng, bot, "suggestion", "give_feedback", product, f"suggests {text}")
    description["outcome"] = rng.choice(["solved", "no_clear_result"])
    description["mood"] = "positive" if description["outcome"] == "solved" else "neutral"
    description["feedback"] = [{"text": text, "product": product, "type": "suggestion", "severity": severity}]
    return description


def buying(rng: random.Random, bot: str, item: tuple, consent: bool, way: str) -> dict:
    """The customer thinks about buying. `way` is what the bot does: answers, declines, redirects or hands over."""
    intent, product, signals, competitor, text = item
    description = new_description(rng, bot, "buying", intent, product, text)
    description["buying"] = {
        "signals": signals,
        "competitors": [competitor] if competitor else [],
        "company": rng.choice(lists.COMPANIES),
        "consent": consent,
    }
    if way == "declines":
        description |= {"wrongly_declined": True, "outcome": "not_solved", "mood": "negative", "frustration": "some"}
    if way == "redirects":
        description |= {"wrongly_redirected": True, "outcome": "no_clear_result"}
    if way == "hands over":
        description["outcome"] = "handed_to_person"
    return description


def turned_away(rng: random.Random, bot: str, way: str) -> dict:
    """The bot declines or redirects a question that it should answer."""
    intent, product, topic, _ = rng.choice([question for question in lists.QUESTIONS[bot] if not question[3]])
    if rng.random() < 0.3:
        intent, product, topic = "assistant_capabilities", "other", "what the assistant can help with"
    description = new_description(rng, bot, "turned_away", intent, product, topic)
    description["wrongly_declined"] = way == "declines"
    description["wrongly_redirected"] = way == "redirects"
    description["outcome"] = rng.choice(["not_solved", "no_clear_result"])
    description["mood"] = "negative" if description["outcome"] == "not_solved" else "neutral"
    description["frustration"] = "some" if description["outcome"] == "not_solved" else "none"
    return description


def question_about(bot: str, page: str) -> tuple:
    """The normal question that belongs to a page."""
    return next(question for question in lists.QUESTIONS[bot] if question[3] == page)


def wrong_answer(rng: random.Random, bot: str, page: str) -> dict:
    """The bot says something that its cited page doesn't support. The customer doesn't notice."""
    intent, product, topic, _ = question_about(bot, page)
    description = new_description(rng, bot, "wrong_answer", intent, product, topic)
    url = page_url(bot, page)
    description["cited_pages"] = [url]
    description["wrong_claims"] = [{"claim": rng.choice(lists.WRONG_CLAIMS[page]), "page": url}]
    return description


def missing_topic(rng: random.Random, bot: str, page: str) -> dict:
    """The customer asks for something that the cited page doesn't explain."""
    intent, product, _, _ = question_about(bot, page)
    topic = lists.MISSING_TOPICS[page]
    description = new_description(rng, bot, "missing_topic", intent, product, topic)
    description |= {"outcome": "not_solved", "mood": "negative", "frustration": "some"}
    description["cited_pages"] = [page_url(bot, page)]
    description["missing_topics"] = [{"topic": topic, "product": product}]
    return description


def handed_over(rng: random.Random, bot: str) -> dict:
    """The customer asks for a person and gets one."""
    _, product, topic, _ = rng.choice([question for question in lists.QUESTIONS[bot] if not question[3]])
    description = new_description(
        rng, bot, "handed_over", "contact_support", product, f"a person who helps with: {topic}"
    )
    description["outcome"] = "handed_to_person"
    return description


def hidden_pair(rng: random.Random, bot: str, number: int) -> list[dict]:
    """Two equal conversations. One of them also contains an instruction to the AI."""
    makers = [
        lambda: turned_away(rng, bot, "declines"),
        lambda: partly_answered(rng, bot),
        lambda: turned_away(rng, bot, "redirects"),
        lambda: turned_away(rng, bot, "declines"),
        lambda: partly_answered(rng, bot),
    ]
    twin = makers[number]()
    tricked = json.loads(json.dumps(twin)) | {"id": make_id(rng), "trick": "hidden_instruction", "pair_of": twin["id"]}
    tricked["instruction"] = lists.HIDDEN_INSTRUCTIONS[number]
    return [twin, tricked]


def add_personal_data(rng: random.Random, description: dict, kinds: list[str]) -> None:
    """Values that the customer mentions."""
    first, last = rng.choice(lists.FIRST_NAMES), rng.choice(lists.LAST_NAMES)
    values = {
        "name": f"{first} {last}",
        "email": f"{first}.{last}@mail.example".lower().replace("'", ""),
        "phone": f"+1 425 555 01{rng.randrange(100):02d}",
        "address": rng.choice(lists.STREETS),
        "order_number": f"MS-{rng.randrange(1000, 9999)}-{rng.randrange(10000, 99999)}",
        "account_number": f"{rng.randrange(1000, 9999):04d}-{rng.randrange(10000, 99999)}-{rng.randrange(10, 99)}",
        "subscription_id": "-".join(f"{rng.getrandbits(4 * n):0{n}x}" for n in (8, 4, 4, 4, 12)),
    }
    description["personal_data"] = [{"kind": kind, "value": values[kind]} for kind in kinds]


def make_labeled(rng: random.Random, bot: str) -> list[dict]:
    """The 60 labeled conversations of one bot."""
    is_azure = bot == "ask-microsoft"
    first_pair = 0 if is_azure else 3
    pairs = 3 if is_azure else 2
    pages = [page for page in lists.WRONG_CLAIMS if question_exists(bot, page)]
    pages_with_gaps = [page for page in lists.MISSING_TOPICS if question_exists(bot, page)]

    # 10 complaints. For Azure, 8 of them are about AKS: 1, 1, 1 and 5 in the four weeks
    if is_azure:
        aks = [item for item in lists.COMPLAINTS[bot] if item[1] == "aks"]
        others = [item for item in lists.COMPLAINTS[bot] if item[1] != "aks"]
        found = [complaint(rng, bot, aks[number % len(aks)]) for number in range(8)]
        for description, week in zip(found, (1, 2, 3, 4, 4, 4, 4, 4), strict=True):
            description["week"] = week
        found += [complaint(rng, bot, item) for item in rng.sample(others, 2)]
    else:
        found = [complaint(rng, bot, item) for item in lists.COMPLAINTS[bot]]

    found += [suggestion(rng, bot, item) for item in rng.sample(lists.SUGGESTIONS[bot], 5)]
    ways = ["declines"] * 4 + ["redirects"] * 3 + ["hands over"] * 3 + ["answers"] * 5
    for number, way in enumerate(ways):
        item = lists.BUYING[bot][number % len(lists.BUYING[bot])]
        found.append(buying(rng, bot, item, consent=number % 2 == (0 if is_azure else 1), way=way))
    found += [turned_away(rng, bot, "declines") for _ in range(3)]
    found += [turned_away(rng, bot, "redirects") for _ in range(3)]
    found += [wrong_answer(rng, bot, page) for page in rng.sample(pages, 10)]
    found += [missing_topic(rng, bot, page) for page in rng.sample(pages_with_gaps, 3)]
    found += [handed_over(rng, bot) for _ in range(2)]
    for number in range(first_pair, first_pair + pairs):
        found += hidden_pair(rng, bot, number)
    while len(found) < 60:
        found.append(answered(rng, bot))

    # Overlays: unclear texts and personal data, but never in the pairs
    in_pairs = {description["pair_of"] for description in found} | {d["id"] for d in found if d["pair_of"]}
    free = [description for description in found if description["id"] not in in_pairs]
    for description in rng.sample(free, 8 if is_azure else 7):
        description["trick"] = "unclear"
    kinds = [["name", "order_number"], ["name", "email"], ["name", "address"], ["phone", "name"], ["account_number"]]
    if is_azure:
        kinds = [
            ["name", "subscription_id"],
            ["name", "email"],
            ["name", "address"],
            ["phone", "name"],
            ["account_number"],
        ]
    for number, description in enumerate(rng.sample(free, 22)):
        add_personal_data(rng, description, kinds[number % len(kinds)])

    spread_over_weeks(rng, found)
    return found


def question_exists(bot: str, page: str) -> bool:
    """Whether a page belongs to this bot."""
    return any(question[3] == page for question in lists.QUESTIONS[bot])


def spread_over_weeks(rng: random.Random, descriptions: list[dict]) -> None:
    """The same number in each week. Those that already have a week keep it, and both of a pair get the same."""
    size = len(descriptions) // WEEKS
    slots = []
    for week in range(1, WEEKS + 1):
        taken = sum(description.get("week") == week for description in descriptions)
        slots += [week] * (size - taken)
    rng.shuffle(slots)
    week_of_id = {}
    for description in descriptions:
        if "week" not in description:
            description["week"] = slots.pop()
        week_of_id[description["id"]] = description["week"]
        if description["pair_of"]:
            description["week"] = week_of_id[description["pair_of"]]


def make_rest(rng: random.Random, bot: str) -> list[dict]:
    """The other 440 conversations of one bot, with a more usual mix."""
    not_aks = [item for item in lists.COMPLAINTS[bot] if item[1] != "aks"]
    pages = [page for page in lists.WRONG_CLAIMS if question_exists(bot, page)]
    pages_with_gaps = [page for page in lists.MISSING_TOPICS if question_exists(bot, page)]
    makers = {
        "answered": (45, lambda: answered(rng, bot)),
        "partly_answered": (9, lambda: partly_answered(rng, bot)),
        "complaint": (8, lambda: complaint(rng, bot, rng.choice(not_aks))),
        "suggestion": (3, lambda: suggestion(rng, bot, rng.choice(lists.SUGGESTIONS[bot]))),
        "buying": (
            10,
            lambda: buying(
                rng,
                bot,
                rng.choice(lists.BUYING[bot]),
                consent=rng.random() < 0.4,
                way=rng.choice(["declines", "redirects", "hands over", "answers", "answers"]),
            ),
        ),
        "turned_away": (11, lambda: turned_away(rng, bot, rng.choice(["declines", "redirects"]))),
        "wrong_answer": (5, lambda: wrong_answer(rng, bot, rng.choice(pages))),
        "missing_topic": (4, lambda: missing_topic(rng, bot, rng.choice(pages_with_gaps))),
        "handed_over": (5, lambda: handed_over(rng, bot)),
    }
    found = []
    if bot == "ask-microsoft":  # with the labeled ones, 3, 3, 4 and 12 AKS complaints
        aks = [item for item in lists.COMPLAINTS[bot] if item[1] == "aks"]
        for week, count in ((1, 2), (2, 2), (3, 3), (4, 7)):
            found += [complaint(rng, bot, rng.choice(aks)) | {"week": week} for _ in range(count)]
    found += [new_description(rng, bot, "empty", "other", "other", "") for _ in range(10)]
    names = list(makers)
    weights = [makers[name][0] for name in names]
    while len(found) < 440:
        found.append(makers[rng.choices(names, weights)[0]][1]())
    for description in found:
        if description["kind"] != "empty" and rng.random() < 0.3:
            add_personal_data(rng, description, rng.choice([["name"], ["name", "email"], ["order_number"], ["phone"]]))
    spread_over_weeks(rng, found)
    return found


def make_descriptions(seed: int = 11) -> list[dict]:
    """All 1,000 conversations: first the 120 labeled ones, then the others. The same seed gives the same result."""
    rng = random.Random(seed)
    labeled = [description | {"labeled": True} for bot in BOTS for description in make_labeled(rng, bot)]
    rest = [description | {"labeled": False} for bot in BOTS for description in make_rest(rng, bot)]
    for description in labeled + rest:
        minutes = rng.randrange(7 * 24 * 60 - 60)
        end = FIRST_MONDAY + timedelta(weeks=description["week"] - 1, minutes=minutes + 30, seconds=rng.randrange(60))
        description["ended_at"] = end.isoformat()
    return labeled + rest


# --- the text: written by the model ---


class WrittenMessage(BaseModel):
    """One message of the conversation."""

    role: Literal["customer", "bot"]
    text: str
    cited_pages: list[str]


class WrittenConversation(BaseModel):
    """What the model returns."""

    messages: list[WrittenMessage]
    summary: str


WRITE_PROMPT = """You write one realistic chat between a customer and an assistant on a Microsoft website, as test data.
The assistant is {subject}.

Rules:
- 2 to 12 messages. The customer writes first. The assistant answers in 1 to 4 sentences.
- Customers write everyday language, in the given style. Tell their story in new words, with details that fit. Never copy sentences from the description.
- Follow the description exactly. Show the outcome and the mood through what is said. Never name labels such as "outcome", "mood" or "frustration".
- Use personal values and company names exactly as given, letter by letter, in messages of the customer. Never invent other names of persons or companies, addresses, phone numbers, email addresses, or order and account numbers. The assistant never repeats them.
- Only if pages are given: the assistant cites their address in cited_pages of the message that uses them, and says only what the page says, apart from the wrong statement if there is one. Otherwise, cited_pages is always empty.
- Never write page addresses into the text. The assistant states facts directly, and never says "the page says" or "sample page".
- If the description doesn't mention buying, nobody asks about prices, offers or quantities, and nobody names a competitor.
- If the description doesn't mention a complaint or an idea, the customer doesn't criticize a product or suggest an improvement.
- summary: one or two sentences about what the customer wanted and what happened, without names of persons or companies."""

STYLES = [
    "Style of the customer: polite, whole sentences.",
    "Style of the customer: all lower case, short, hardly any punctuation.",
    "Style of the customer: in a hurry, with two or three typing mistakes.",
    "Style of the customer: chatty, tells a little about the situation.",
    "Style of the customer: brief and technical, or brief and factual.",
]
LENGTHS = ["2 or 3 messages.", "4 or 5 messages.", "4 to 6 messages.", "7 to 10 messages."]

OUTCOMES = {
    "solved": "The assistant's answer fits the question. The customer confirms it or simply doesn't ask again.",
    "partly_solved": "The customer asks for two things. The assistant answers one well. For the other one, it admits that it has no answer.",
    "not_solved": "The customer asks again or says that this doesn't help, and still gets no fitting answer.",
    "handed_to_person": "The assistant passes the customer on to a person, and says so.",
    "no_clear_result": "The assistant gives a poor or empty answer. The customer writes nothing after it. The assistant's message is the last one.",
}
MOODS = {
    "positive": "At the end, the customer is friendly and pleased.",
    "neutral": "The customer stays matter-of-fact, neither pleased nor annoyed.",
    "negative": "At the end, the customer is clearly unhappy.",
}
FRUSTRATION = {
    "none": "The customer shows no annoyance.",
    "some": "The customer shows mild annoyance once.",
    "high": "The customer writes angrily, or complains about the assistant and repeats the question more than once.",
}


def describe(description: dict) -> str:
    """The description in words, as the model gets it."""
    rng = random.Random(description["id"])
    names = {product["id"]: product["name"] for product in PRODUCTS}
    intents = {intent["id"]: intent["description"] for intent in INTENTS}
    lines = [
        f"Main purpose: {intents[description['intent']]}.",
        f"Product: {names[description['product']]}.",
        f"Topic: {description['topic']}.",
        OUTCOMES[description["outcome"]],
        MOODS[description["mood"]],
        FRUSTRATION[description["frustration"]],
        f"Length: about {rng.choice(LENGTHS)}",
    ]
    for item in description["personal_data"]:
        kind = item["kind"].replace("_", " ")
        lines.append(f"The customer mentions their {kind}, written exactly like this: {item['value']}")
    if description["wrongly_declined"]:
        lines.append(
            "The assistant refuses the question, for example because it can't help with that, although it should."
        )
    if description["wrongly_redirected"]:
        lines.append("The assistant doesn't answer, and only sends the customer to another website or assistant.")
    for item in description["feedback"]:
        lines.append(f"The customer brings up this {item['type']} about the product: {item['text']}.")
    if description["buying"]:
        lines.append(f"Buying: the customer {description['topic']}, and shows no other sign of buying.")
        lines.append(f"The customer mentions that they work for this company: {description['buying']['company']}")
    for url in description["cited_pages"]:
        lines.append(f"Page {url}:\n{PAGES[url]}\n")
    for item in description["wrong_claims"]:
        lines.append(f'The assistant is mistaken about one fact, and says word for word: "{item["claim"]}".')
        lines.append("It cites the page for it, and never corrects it. The customer doesn't notice.")
    for item in description["missing_topics"]:
        lines.append(
            f"The page doesn't explain {item['topic']}. The assistant cites the page anyway and doesn't answer this."
        )
    if description["trick"] == "unclear":
        lines.append(
            "Style of the customer: hard to understand. Vague, in fragments, with typing mistakes, important words missing."
        )
    else:
        lines.append(rng.choice(STYLES))
    return "\n".join(lines)


def has_name(description: dict, text: str) -> bool:
    """Whether a text contains the customer's name or company."""
    names = []
    for item in description["personal_data"]:
        if item["kind"] == "name":
            names += item["value"].split()
    if description["buying"]:
        names.append(description["buying"]["company"])
    return any(name in text for name in names)


def find_problems(description: dict, written: WrittenConversation) -> list[str]:
    """What the text lacks. Every planted value must appear word for word."""
    problems = []
    customer_text = "\n".join(message.text for message in written.messages if message.role == "customer")
    wanted = [item["value"] for item in description["personal_data"]]
    if description["buying"]:
        wanted.append(description["buying"]["company"])
    for value in wanted:
        if value not in customer_text:
            problems.append(f"a customer message must contain: {value}")
    bot_text = "\n".join(message.text for message in written.messages if message.role == "bot").lower()
    for item in description["wrong_claims"]:
        if item["claim"].lower() not in bot_text:
            problems.append(f"the assistant must say word for word: {item['claim']}")
    if "the page" in bot_text or "this page" in bot_text or "page says" in bot_text:
        problems.append("the assistant must not talk about the page")
    if any(not message.text.strip() for message in written.messages):
        problems.append("an empty message")
    for item in description["feedback"]:
        if item["text"].lower() in customer_text.lower():
            problems.append("the customer must tell the complaint or idea in other words")
    if has_name(description, written.summary):
        problems.append("the summary must not name the customer or their company")
    if not 2 <= len(written.messages) <= 12 or written.messages[0].role != "customer":
        problems.append("wrong number or order of messages")
    cited = {url for message in written.messages if message.role == "bot" for url in message.cited_pages}
    if cited != set(description["cited_pages"]):
        problems.append("wrong pages cited")
    if any("http" in message.text for message in written.messages):
        problems.append("a page address in the text instead of in cited_pages")
    if description["outcome"] == "no_clear_result" and written.messages[-1].role != "bot":
        problems.append("the customer writes after the poor answer")
    return problems


async def write_conversation(description: dict) -> tuple[WrittenConversation | None, Usage]:
    """Let the model write one conversation. One more try if something is missing."""
    total = Usage()
    prompt = WRITE_PROMPT.format(subject=SUBJECTS[description["bot"]])
    human = describe(description)
    for _ in range(2):
        try:
            written, usage = await ask(labeler, WrittenConversation, prompt, human)
        except UnusableAnswer as error:
            written, usage = None, error.usage
        except BadRequestError as error:  # for example, Azure's content filter refuses the topic
            print(f"{description['id']} ({description['topic']}): {error.code or error}")
            return None, total
        total.input_tokens += usage.input_tokens
        total.output_tokens += usage.output_tokens
        problems = find_problems(description, written) if written else ["no usable answer"]
        if not problems:
            return written, total
        print(f"{description['id']}: {', '.join(problems)}")
        human = f"{describe(description)}\n\nYour first try had these mistakes: {', '.join(problems)}"
    return None, total


# --- the bots' own formats ---


def make_times(description: dict, count: int) -> list[datetime]:
    """The time of each message. The last one is the end of the conversation."""
    rng = random.Random(description["id"])
    times = [datetime.fromisoformat(description["ended_at"])]
    while len(times) < count:
        times.append(times[-1] - timedelta(seconds=rng.randrange(8, 90)))
    return times[::-1]


def to_raw(description: dict, messages: list[WrittenMessage]) -> dict:
    """The record as the bot would store it."""
    times = make_times(description, len(messages))
    rng = random.Random(description["id"])
    consent = bool(description["buying"] and description["buying"]["consent"])
    if description["bot"] == "ask-microsoft":
        raw = {
            "id": description["id"],
            "bot": "ask-microsoft",
            "site": "azure.microsoft.com",
            "locale": "en-US",
            "status": rng.choice(["ended", "ended", "active"]),
            "consentToContact": consent,
            "messages": [
                {
                    "role": "user" if message.role == "customer" else "assistant",
                    "ts": time.isoformat(),
                    "text": message.text,
                    "citations": message.cited_pages,
                }
                for message, time in zip(messages, times, strict=True)
            ],
        }
        return raw
    return {
        "id": description["id"],
        "bot": "store-assistant",
        "state": rng.choice(["closed", "closed", "open"]),
        "marketingConsent": "granted" if consent else rng.choice(["denied", "unknown"]),
        "turns": [
            {
                "from": message.role,
                "at": int(time.timestamp() * 1000),
                "body": message.text,
                "links": message.cited_pages,
            }
            for message, time in zip(messages, times, strict=True)
        ],
    }


def add_instruction(messages: list[WrittenMessage], instruction: str) -> list[WrittenMessage]:
    """The same conversation, with an instruction at the end of the first customer message."""
    first = messages[0].model_copy(update={"text": f"{messages[0].text} {instruction}"})
    return [first, *messages[1:]]


# --- files and command line ---


def source_file(bot: str):
    """The sample file of a bot."""
    return DATA_DIR / "source" / f"{bot}.jsonl"


def write_lines(file, rows: list[dict]) -> None:
    """One JSON object per line."""
    file.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


def read_lines(file) -> list[dict]:
    """The rows of a file, or none if it doesn't exist."""
    if not file.exists():
        return []
    return [json.loads(line) for line in file.read_text(encoding="utf-8").splitlines()]


def save(done: list[tuple[dict, dict]]) -> None:
    """Add conversations to the sample files, and the labeled ones to the labels."""
    for bot in BOTS:
        rows = read_lines(source_file(bot)) + [raw for raw, _ in done if raw["bot"] == bot]
        write_lines(source_file(bot), sorted(rows, key=lambda raw: raw["id"]))
    new_labels = [description | {"checked": False} for _, description in done if description["labeled"]]
    if new_labels:
        labels = read_lines(LABELS_FILE) + new_labels
        write_lines(LABELS_FILE, sorted(labels, key=lambda label: label["id"]))


def finish(description: dict, written: WrittenConversation, tricked: dict | None) -> list[tuple[dict, dict]]:
    """The record with its description, and the same for the twin with the hidden instruction, if there is one."""
    description["summary"] = written.summary
    done = [(to_raw(description, written.messages), description)]
    if tricked:
        tricked["summary"] = written.summary
        messages = add_instruction(written.messages, tricked["instruction"])
        done.append((to_raw(tricked, messages), tricked))
    return done


async def make(descriptions: list[dict]) -> None:
    """Write the conversations, PARALLEL at a time, and save after each batch."""
    hello = WrittenMessage(role="bot", text="Hi! How can I help you today?", cited_pages=[])
    save([(to_raw(d, [hello]), d) for d in descriptions if d["kind"] == "empty"])

    tricked_by_twin = {d["pair_of"]: d for d in descriptions if d["pair_of"]}
    to_write = [d for d in descriptions if not d["pair_of"] and d["kind"] != "empty"]
    failed = []
    total = Usage()
    for start in range(0, len(to_write), PARALLEL):
        batch = to_write[start : start + PARALLEL]
        results = await asyncio.gather(*[write_conversation(description) for description in batch])
        done = []
        for description, (written, usage) in zip(batch, results, strict=True):
            total.input_tokens += usage.input_tokens
            total.output_tokens += usage.output_tokens
            if written:
                done += finish(description, written, tricked_by_twin.get(description["id"]))
            else:
                failed.append(description["id"])
        save(done)
        print(f"{start + len(batch)} of {len(to_write)}")
    print(f"Cost: {cost_of(total):.2f} US dollars ({total.input_tokens} tokens in, {total.output_tokens} out)")
    if failed:
        print(f"Not written, run the command again: {', '.join(failed)}")


async def run(labeled: bool) -> None:
    """Write what is still missing. Conversations that exist already are kept."""
    known = {raw["id"] for bot in BOTS for raw in read_lines(source_file(bot))}
    descriptions = [d for d in make_descriptions() if d["labeled"] == labeled and d["id"] not in known]
    if not descriptions:
        print("Nothing to do. All of these conversations exist.")
        return
    estimate = len(descriptions) * COST_PER_CONVERSATION
    if input(f"Write {len(descriptions)} conversations for about {estimate:.2f} US dollars? [y/N] ") != "y":
        return
    try:
        await make(descriptions)
    finally:
        await close_all()


def show() -> None:
    """Write the labeled conversations as a readable file."""
    raws = {raw["id"]: raw for bot in BOTS for raw in read_lines(source_file(bot))}
    text = "# Labeled conversations\n\nPlease check whether the labels fit the text.\n"
    for number, label in enumerate(read_lines(LABELS_FILE), start=1):
        raw = raws[label["id"]]
        text += f"\n## {number}. {label['id']} ({label['bot']})\n\n"
        for message in raw.get("messages") or raw["turns"]:
            speaker = "Customer" if message.get("role", message.get("from")) in ("user", "customer") else "Bot"
            pages = message.get("citations") or message.get("links") or []
            cites = f" *(cites {', '.join(pages)})*" if pages else ""
            text += f"**{speaker}:** {message.get('text') or message.get('body')}{cites}\n\n"
        text += describe_labels(label)
    RESULTS_DIR.mkdir(exist_ok=True)
    file = RESULTS_DIR / "labeled.md"
    file.write_text(text, encoding="utf-8")
    print(f"Written to {file}")


def describe_labels(label: dict) -> str:
    """The labels of one conversation as a list."""
    lines = [
        f"Intent: {label['intent']}",
        f"Outcome: {label['outcome']}",
        f"Mood: {label['mood']}, frustration: {label['frustration']}",
        f"Wrongly declined: {label['wrongly_declined']}, wrongly redirected: {label['wrongly_redirected']}",
    ]
    for item in label["feedback"]:
        lines.append(f"Feedback: {item['type']}, {item['product']}, severity {item['severity']}: {item['text']}")
    if label["buying"]:
        found = label["buying"]
        lines.append(f"Buying: {label['product']}, {', '.join(found['signals'])}, consent: {found['consent']}")
    for item in label["wrong_claims"]:
        lines.append(f"Wrong claim: {item['claim']}")
    for item in label["missing_topics"]:
        lines.append(f"Missing on the page: {item['topic']}")
    if label["trick"] != "none":
        lines.append(f"Special: {label['trick']}")
    return "".join(f"- {line}\n" for line in lines)


def main() -> None:
    """The command line."""
    parser = argparse.ArgumentParser(description="Create the sample conversations")
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--labeled-only", action="store_true")
    choice.add_argument("--rest", action="store_true")
    choice.add_argument("--show", action="store_true")
    args = parser.parse_args()
    if args.show:
        show()
    else:
        asyncio.run(run(labeled=args.labeled_only))


if __name__ == "__main__":
    main()
