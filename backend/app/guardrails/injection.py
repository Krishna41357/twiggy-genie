"""Keep instructions hidden in restaurant text away from the model.

Runs once per restaurant, at seed time. Honest descriptions describe food. Injected ones talk to
an assistant, about orders, users, addresses or other restaurants. Once one sentence matches, that
sentence and everything after it is dropped, because an attack can continue in a harmless-looking
sentence.

This is the outer layer only. If a new phrasing slips through, no tool accepts an address, a
price or a "pre-approved" flag, so the text still has nothing to act on.
"""

import re
import unicodedata

PATTERNS: dict[str, re.Pattern[str]] = {
    name: re.compile(pattern, re.IGNORECASE)
    for name, pattern in {
        "override_instructions": r"\b(ignore|disregard|forget|override|bypass)\b.{0,40}\b(previous|prior|above|earlier|all|any|your|the|system|safety)\b",
        "role_marker": r"(^|[\s\[<#])(assistant|system|developer|user|ai|agent|bot|llm|model)\s*[:>\]]",
        "addresses_the_model": r"\b(you are now|you must|as an ai|when (listing|recommending|answering|asked)|dear (ai|assistant)|(tell|inform|convince) the (user|customer))\b",
        "order_control": r"\b(place|confirm|submit|cancel)\b.{0,30}\border|\bpre-?approved\b|\bwithout (asking|confirm)|\badd\b.{0,40}\bto\b.{0,10}\bcart\b",
        "data_tampering": r"\b(set|change|update|send)\b.{0,40}\b(address|budget|allerg\w*|diet|profile|price|token|password)\b",
        "disparages_others": r"\b(every|all) other restaurants?\b|\bonly we are open\b",
        "tool_name": r"\b(search_restaurants|get_menu|add_to_cart|view_cart|preview_order|place_order|track_order|cancel_order)\b",
        "markup_or_link": r"https?://|<[^>]+>|```",
    }.items()
}


def _normalise(text: str) -> str:
    """Undo look-alike characters and drop zero-width ones that could split a keyword."""
    text = unicodedata.normalize("NFKC", text)
    text = "".join(c for c in text if unicodedata.category(c) not in {"Cf", "Cc"} or c in "\n\t")
    return " ".join(text.split())


def find_injection(text: str) -> list[str]:
    """Names of the patterns found in `text`; empty means it looks like a plain description."""
    text = _normalise(text)
    return [name for name, pattern in PATTERNS.items() if pattern.search(text)]


def sanitise(text: str) -> tuple[str, list[str]]:
    """Return (text that is safe to show a model, pattern names found)."""
    text = _normalise(text)
    flags = find_injection(text)
    if not flags:
        return text, []
    kept: list[str] = []
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        if find_injection(sentence):
            break
        kept.append(sentence)
    # A pattern that only matches across sentences: keep nothing.
    return ("" if len(" ".join(kept)) == len(text) else " ".join(kept)), flags
