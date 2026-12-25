"""The price limit a user states in chat, such as "under 150".

The server only knows the profile's budget. This one exists only in the conversation, so Genie reads
it in code and won't show a preview above it until the user agrees to raise it.
"""

import re

from app.agent.hindi import respell

AMOUNT = r"(?:₹|rs\.?|inr)?\s*(\d[\d,]*)\b"
# "Under 30 minutes" and "within 5 km" aren't prices. "Under 200 each" isn't a limit for the order.
NOT_AN_ORDER_LIMIT = (
    r"(?!\s*(?:rs\.?|rupees?|₹)?\s*"
    r"(?:-?\s*(?:min|mins|minutes?|hours?|hrs?|km|kms|kilomet(?:re|er)s?|k?cal|calories|stars?)\b|%|each\b|per\b|a head\b))"
)
LIMIT = re.compile(
    r"(?:\b(?:under|below|within|less than|not more than|no more than|at most|max(?:imum)?|"
    r"up ?to|budget(?: is| of)?|limit(?: is| of| to)?)\s*:?\s*" + AMOUNT + NOT_AN_ORDER_LIMIT + r")"
    r"|(?:"
    + AMOUNT
    + r"\s*(?:rs\.?|rupees?|rupa?ye?)?\s*(?:ke (?:andar|neeche|niche)|se kam|tak|or less|max)\b)",
    re.IGNORECASE,
)
NO_LIMIT = re.compile(
    r"\b(?:no (?:price )?limit|any (?:price|budget)|(?:price|budget|cost) (?:doesn'?t|does not) matter|"
    r"(?:ignore|forget) (?:the|my) (?:price |budget )?(?:limit|budget))\b",
    re.IGNORECASE,
)


WHOLE_ORDER = re.compile(r"\b(?:whole|entire|total|altogether|everything|budget)\b", re.IGNORECASE)
MIN_PRICE = 50  # nothing is cheaper, so "max 2 dosas" and "under 4 stars" can't be prices


def read_limit(text: str, current: int | None = None) -> int | None:
    """The limit after this message: a newly stated one, none if waived, otherwise unchanged."""
    text = respell(text).replace("’", "'")
    if NO_LIMIT.search(text):
        return None
    stated = [int((m[1] or m[2]).replace(",", "")) for m in LIMIT.finditer(text)]
    stated = [amount for amount in stated if amount >= MIN_PRICE]
    return stated[-1] if stated else current
