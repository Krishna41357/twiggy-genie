"""Hindi in its own script, which is how speech recognition writes Hinglish.

The yes/no and price checks know Hinglish in Latin letters, so the few words they look for are
respelled for them. The model gets the user's own text.
"""

import re
import unicodedata

NUKTA = "\u093c"  # the dot in ज़, which people and browsers often leave out

SPELLINGS = {
    "haan": "हाँ हां हा",
    "ji": "जी",
    "theek": "ठीक",
    "hai": "है",
    "kar": "कर",
    "karo": "करो करें करिए करिये",
    "dijiye": "दीजिए दीजिये",
    "yes": "यस",
    "ok": "ओके",
    "confirm": "कन्फर्म कंफर्म",
    "please": "प्लीज",
    "order": "ऑर्डर आर्डर ओर्डर",
    "no": "नो",
    "nahi": "नहीं नही ना",
    "mat": "मत",
    "cancel": "कैंसिल कैंसल कैंसेल रद्द",
    "it": "इसे इसको",
    "under": "अंडर",
    "budget": "बजट",
    "ke": "के",
    "se": "से",
    "kam": "कम",
    "andar": "अंदर अन्दर",
    "neeche": "नीचे",
    "tak": "तक",
    "rupees": "रुपये रुपए रूपये रूपए रुपया रुपयों",
    "minutes": "मिनट",
    "whole": "पूरा पूरे पूरी",
    "total": "कुल टोटल",
}
LATIN = {hindi: latin for latin, spelled in SPELLINGS.items() for hindi in spelled.split()}


def respell(text: str) -> str:
    """Known Hindi words in Latin letters; everything else stays as it was."""
    text = unicodedata.normalize("NFC", text).replace(NUKTA, "")
    # On its own दो also means "two", so it only counts as "do it" after another verb.
    text = re.sub(r"\b(कर|दे)\s*दो(?![\u0900-\u0963])", "kar do", text)
    return re.sub(r"[\u0900-\u0963]+", lambda m: LATIN.get(m[0], m[0]), text)
