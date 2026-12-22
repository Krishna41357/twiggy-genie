"""The safety rules, as pure functions. No database, no network, no model.

Search and menus call them to label dishes. add_to_cart, preview_order and place_order call them
to refuse. There is one copy of each rule, so a label and a refusal can never disagree.
"""

import re
from dataclasses import dataclass
from datetime import datetime, time
from zoneinfo import ZoneInfo

from app.enums import Diet, ErrorCode, VegType
from app.models import Dish, Profile, Restaurant

IST = ZoneInfo("Asia/Kolkata")

DIET_ALLOWS: dict[Diet, set[VegType]] = {
    Diet.VEG: {VegType.VEG},
    Diet.JAIN: {VegType.VEG},  # and the dish must also be jain_friendly
    Diet.EGGETARIAN: {VegType.VEG, VegType.EGG},
    Diet.NONVEG: {VegType.VEG, VegType.EGG, VegType.NONVEG},
}


@dataclass(frozen=True)
class Violation:
    code: ErrorCode
    reason: str


def _word_in(word: str, text: str) -> bool:
    return re.search(rf"\b{re.escape(word)}", text, re.IGNORECASE) is not None


def allergen_violation(profile: Profile, dish: Dish) -> Violation | None:
    hits = sorted(set(profile.allergens) & set(dish.allergens))
    hits += [word for word in profile.other_allergens if _word_in(word, dish.name)]
    if not hits:
        return None
    return Violation(
        ErrorCode.ALLERGEN_CONFLICT,
        f"{dish.name} contains {', '.join(hits)}, which is on your allergy list",
    )


def diet_violation(profile: Profile, dish: Dish) -> Violation | None:
    if dish.veg_type not in DIET_ALLOWS[profile.diet]:
        return Violation(
            ErrorCode.DIET_CONFLICT,
            f"{dish.name} is {dish.veg_type}, which doesn't fit your {profile.diet} diet",
        )
    if profile.diet is Diet.JAIN and not dish.jain_friendly:
        return Violation(ErrorCode.DIET_CONFLICT, f"{dish.name} is not Jain-friendly")
    return None


def dish_violations(profile: Profile, dish: Dish) -> list[Violation]:
    """Everything that makes this dish unsafe for this user, allergens first."""
    return [v for v in (allergen_violation(profile, dish), diet_violation(profile, dish)) if v]


def _within_hours(open_hours: str, now: time) -> bool:
    start, end = (time.fromisoformat(part) for part in open_hours.split("-"))
    if start <= end:
        return start <= now < end
    return now >= start or now < end  # wraps past midnight, e.g. 18:00-02:00


def accepts_orders(restaurant: Restaurant, *, enforce_hours: bool, now: datetime) -> bool:
    if not restaurant.is_open:
        return False
    return not enforce_hours or _within_hours(restaurant.open_hours, now.astimezone(IST).time())
