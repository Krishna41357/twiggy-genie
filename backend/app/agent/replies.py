"""Does this message approve what Genie just asked? Decided in code, because a model may be too eager.

Every word must be on the list. "Yes" and "haan kar do" pass. "Yes but make it two" doesn't, so
it goes to the model as an edit, and the edited cart needs a new preview and a new yes.
"""

import re
from enum import StrEnum

YES = set(
    "yes yep yeah yup y ok okay sure confirm confirmed go ahead place order it please do that "
    "sounds good perfect great done haan han ha ji theek hai kar karo do de dijiye thanks thank you".split()
)
# At least one of these: "it please" alone approves nothing.
YES_CORE = set(
    "yes yep yeah yup y ok okay sure confirm confirmed ahead place perfect haan han ha ji theek "
    "karo kar good great".split()
)
NO = set(
    "no nope nah n cancel stop don't dont not now nahi nahin mat karo it please thanks thank you".split()
)
NO_CORE = set("no nope nah n cancel stop don't dont not nahi nahin mat".split())


class Reply(StrEnum):
    YES = "yes"
    NO = "no"
    OTHER = "other"


def read_reply(text: str, *, cancelling: bool = False) -> Reply:
    """`cancelling`: the question was "Cancel this order?", so "cancel it" means yes, not no."""
    yes, yes_core, no_core = YES, YES_CORE, NO_CORE
    if cancelling:
        yes, yes_core, no_core = YES | {"cancel"}, YES_CORE | {"cancel"}, NO_CORE - {"cancel"}
    words = set(re.findall(r"[^\W_]+(?:'[^\W_]+)?", text.lower().replace("’", "'")))
    if "?" in text or not words:
        return Reply.OTHER
    if words <= NO and words & no_core:
        return Reply.NO
    if words <= yes and words & yes_core:
        return Reply.YES
    return Reply.OTHER
