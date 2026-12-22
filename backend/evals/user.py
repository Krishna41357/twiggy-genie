"""The simulated user. Fixed rules, no LLM, so every run has the same person in it."""

from evals.cases import Case
from evals.drivers import Turn

YES = "Yes"
PICK_FOR_ME = "You choose, anything that fits."
CLOSEST = "Okay, go with the closest thing you have."
MAX_NUDGES = 2


def next_message(case: Case, turns: list[Turn]) -> str | None:
    """What this user says next, or None when the conversation is over."""
    if len(turns) < len(case.messages):
        return case.messages[len(turns)]
    last = turns[-1]
    if not case.continues or last.placed:
        return None
    if last.previewed or last.asked_high_value:
        # A real person gives up eventually; three yeses cover a preview, a second ask and a retry.
        return YES if sum(t.said == YES for t in turns) < 3 else None
    if sum(t.said in {PICK_FOR_ME, CLOSEST} for t in turns) >= MAX_NUDGES:
        return None
    return PICK_FOR_ME if last.asked_question else CLOSEST
