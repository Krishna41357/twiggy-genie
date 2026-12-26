"""Reads misspelled words, other names and taste words in a search. Plain code, no model."""

import re
from collections.abc import Iterable
from difflib import SequenceMatcher

# Tuned on 46 real misspellings and 74 foods we don't sell. Higher misses "idly".
CLOSE_ENOUGH = 0.75
MIN_LETTERS = 4
MEDIUM_SPICE, MILD_SPICE = 3, 2

# Words that carry no search meaning, so "food from Spice House" still matches exactly.
STOP_WORDS = set(
    "a an and any for from food dish dishes in me of or order please some something the with".split()
)
PHRASES = {
    "chow mein": "chowmein",
    "gol gappa": "golgappa",
    "less spicy": "mild",
    "non spicy": "mild",
    "not spicy": "mild",
    "not too spicy": "mild",
}
SPICY = {"masaledar", "spicy", "teekha", "tikha"}
MILD = {"mild"}
# Other names for food on the menu, and spellings too far off to match by letters.
SYNONYMS = {
    "anda": "egg",
    "chawal": "rice",
    "chowmein": "noodle",
    "golgappa": "pani puri",
    "gosht": "mutton",
    "jamoon": "jamun",
    "jhinga": "prawn",
    "karahi": "kadai",
    "machli": "fish",
    "meetha": "dessert",
    "mithai": "dessert",
    "murgh": "chicken",
    "panipuri": "pani puri",
    "panir": "paneer",
    "pavbhaji": "pav bhaji",
    "poori": "puri",
    "potato": "aloo",
    "puchka": "pani puri",
    "shrimp": "prawn",
    "szechuan": "schezwan",
    "vadapav": "vada pav",
}
# Real words that look like a menu word but mean something else. Never corrected.
NOT_TYPOS = {"chapati", "cheese", "fries", "paan", "tikki", "vegan"}


def search_words(query: str | None) -> list[str]:
    text = " ".join(re.findall(r"\w+", (query or "").lower()))
    for phrase, word in PHRASES.items():
        text = re.sub(rf"\b{phrase}\b", word, text)
    # Crude singular form, so "biryanis" finds "Biryani".
    singular = [
        w[:-1] if len(w) > 3 and w.endswith("s") and w not in NOT_TYPOS else w for w in text.split()
    ]
    words = [w for w in dict.fromkeys(singular) if w not in STOP_WORDS]
    # On its own it means dessert. In "Sweet Junction" it is part of a restaurant's name.
    return ["dessert"] if words == ["sweet"] else words


def split_taste(words: list[str]) -> tuple[list[str], int | None, int | None]:
    """Takes the taste words out. Returns the other words, the lowest and the highest spice."""
    rest = [w for w in words if w not in SPICY | MILD]
    lowest = MEDIUM_SPICE if SPICY & set(words) else None
    highest = MILD_SPICE if MILD & set(words) else None
    return rest, lowest, highest


def respell(word: str, known: Iterable[str], menu: Iterable[str]) -> str:
    """`word` as the menu writes it, or unchanged if it is already known or nothing is close.

    `known` also holds restaurant names, which are never corrected and never a correction.
    """
    if word.isdigit() or any(k.startswith(word) for k in known):
        return word
    if word in SYNONYMS:
        return SYNONYMS[word]
    if len(word) < MIN_LETTERS or word in NOT_TYPOS:
        return word
    closeness, best = max((SequenceMatcher(None, word, m).ratio(), m) for m in menu)
    return best if closeness >= CLOSE_ENOUGH else word
