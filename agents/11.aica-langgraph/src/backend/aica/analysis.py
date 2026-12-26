"""The analysis of one conversation. Step 3 writes it; until then this only fixes the shape of its result."""

from dataclasses import dataclass

from aica.clients import Usage
from aica.masking import Masked
from aica.models import Conversation, Labels


@dataclass
class Result:
    """What the analysis of one conversation gives."""

    status: str  # "counted", "review" or "held"
    reason: str
    labels: Labels | None
    usage: Usage


async def analyze(conversation: Conversation, masked: Masked) -> Result:
    """Label one masked conversation."""
    raise NotImplementedError("The analysis is written in step 3")
