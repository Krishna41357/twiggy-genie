"""Dishes that suit the time of day and the weather, for the start of a chat. No model involved.

Safety is a filter: diet, allergies, city, opening state and budget remove a dish. Time and weather
only change the order, so a user with few safe dishes still gets suggestions.
"""

import json
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, Field, TypeAdapter
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import contains_eager

from app.enums import DishLabel
from app.guardrails.rules import IST, dish_violations
from app.models import Dish, Restaurant, User
from app.schemas import SuggestedDish, SuggestionsOut
from app.services.catalog import dish_eta, is_accepting
from app.services.weather import Weather

LABELS_FILE = Path(__file__).resolve().parents[2] / "data" / "dish_labels.json"
HOW_MANY = 3
# The hour each part of the day starts, in India. Before 5 AM it is still late night.
DAY = [
    (23, DishLabel.LATE_NIGHT),
    (19, DishLabel.DINNER),
    (16, DishLabel.SNACKS),
    (11, DishLabel.LUNCH),
    (5, DishLabel.BREAKFAST),
]


class LabelRow(BaseModel):
    name: str
    labels: set[DishLabel] = Field(min_length=1)


def _load_labels() -> dict[str, set[DishLabel]]:
    rows = TypeAdapter(list[LabelRow]).validate_python(json.loads(LABELS_FILE.read_text("utf-8")))
    return {row.name: row.labels for row in rows}


LABELS = _load_labels()


def plain_name(name: str) -> str:
    """The dish without its size: "Vada Pav (Large)" is "Vada Pav"."""
    return name.split(" (")[0]


def part_of_day(now: datetime) -> DishLabel:
    hour = now.astimezone(IST).hour
    return next((label for start, label in DAY if hour >= start), DishLabel.LATE_NIGHT)


async def suggest(
    session: AsyncSession, user: User, now: datetime, weather: Weather | None
) -> SuggestionsOut:
    profile = user.profile
    time_label = part_of_day(now)
    weather_label = weather.label if weather else None

    def rank(dish: Dish) -> tuple:
        """Lower is better: suits both, then the time, then the weather, then neither."""
        labels = LABELS.get(plain_name(dish.name), set())
        eta = dish_eta(profile, dish.restaurant, dish.prep_minutes)
        return (time_label not in labels, weather_label not in labels, -dish.rating, eta, dish.id)

    dishes = await session.scalars(
        select(Dish)
        .join(Dish.restaurant)
        .options(contains_eager(Dish.restaurant))
        .where(Restaurant.city == profile.city, Dish.price <= profile.default_budget)
    )
    safe = [d for d in dishes if is_accepting(d.restaurant) and not dish_violations(profile, d)]
    best: dict[
        str, Dish
    ] = {}  # one per kind of dish, so three sizes of one dish can't fill the list
    for dish in sorted(safe, key=rank):
        best.setdefault(plain_name(dish.name), dish)

    return SuggestionsOut(
        city=profile.city,
        part_of_day=time_label,
        weather=weather_label,
        feels_like=round(weather.feels_like) if weather else None,
        dishes=[
            SuggestedDish(
                dish_id=dish.id,
                name=dish.name,
                restaurant_name=dish.restaurant.name,
                price=dish.price,
                rating=dish.rating,
                eta_minutes=dish_eta(profile, dish.restaurant, dish.prep_minutes),
                suits=[
                    label
                    for label in (time_label, weather_label)
                    if label in LABELS.get(plain_name(dish.name), set())
                ],
            )
            for dish in list(best.values())[:HOW_MANY]
        ],
    )
