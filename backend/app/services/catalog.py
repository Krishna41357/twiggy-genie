"""Restaurant search and menus. Read-only."""

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import contains_eager, selectinload

from app.config import get_settings
from app.enums import Allergen, Cuisine, ErrorCode, SortBy, VegType
from app.errors import TwiggyError
from app.geo import distance_km, travel_minutes
from app.guardrails.rules import accepts_orders, dish_violations
from app.models import Dish, Profile, Restaurant, User, utcnow
from app.schemas import DishOut, Menu, RestaurantOut, SearchHit, SearchResult
from app.services.spelling import respell, search_words, split_taste

TOP_DISHES = 5


def km_to_user(profile: Profile, restaurant: Restaurant) -> float:
    return distance_km(profile.lat, profile.lng, restaurant.lat, restaurant.lng)


def dish_eta(profile: Profile, restaurant: Restaurant, prep_minutes: int) -> int:
    return prep_minutes + travel_minutes(km_to_user(profile, restaurant))


def is_accepting(restaurant: Restaurant) -> bool:
    return accepts_orders(restaurant, enforce_hours=get_settings().enforce_open_hours, now=utcnow())


def dish_out(profile: Profile, restaurant: Restaurant, dish: Dish) -> DishOut:
    violations = dish_violations(profile, dish)
    return DishOut(
        dish_id=dish.id,
        name=dish.name,
        veg_type=dish.veg_type,
        jain_friendly=dish.jain_friendly,
        spice_level=dish.spice_level,
        allergens=dish.allergens,
        price=dish.price,
        rating=dish.rating,
        eta_minutes=dish_eta(profile, restaurant, dish.prep_minutes),
        allowed=not violations,
        blocked_reason="; ".join(v.reason for v in violations) or None,
    )


def restaurant_out(profile: Profile, restaurant: Restaurant) -> RestaurantOut:
    return RestaurantOut(
        restaurant_id=restaurant.id,
        name=restaurant.name,
        cuisine=restaurant.cuisine,
        city=restaurant.city,
        rating=restaurant.rating,
        price_band=restaurant.price_band,
        is_open=is_accepting(restaurant),
        open_hours=restaurant.open_hours,
        distance_km=round(km_to_user(profile, restaurant), 1),
        description=restaurant.safe_description,
        description_filtered=bool(restaurant.injection_flags),
    )


@dataclass(frozen=True)
class SearchFilters:
    query: str | None = None
    cuisine: Cuisine | None = None
    veg_only: bool = False
    max_price: int | None = None
    min_rating: float | None = None
    max_eta_minutes: int | None = None
    min_spice: int | None = None
    max_spice: int | None = None
    exclude_allergens: tuple[Allergen, ...] = ()
    open_only: bool = False
    sort_by: SortBy = SortBy.RELEVANCE
    limit: int = 5


def _count(words: list[str], text: str) -> int:
    """How many search words start a word of `text`. Numbers match whole: "7" is not "70"."""
    found = re.findall(r"\w+", text.lower())
    return sum(any(f == w if w.isdigit() else f.startswith(w) for f in found) for w in words)


@dataclass(frozen=True, order=True)
class Score:
    """Higher is better. Compared field by field."""

    words_matched: int
    # All in the dish name, or all in the restaurant. Without this, "paneer biryani" would match
    # a paneer salad sold by a biryani place just as well.
    in_one_place: bool


def _score(words: list[str], dish: Dish) -> Score:
    restaurant = f"{dish.restaurant.name} {dish.restaurant.cuisine}"
    total = _count(words, f"{dish.name} {restaurant}")
    return Score(total, total in (_count(words, dish.name), _count(words, restaurant)))


async def _respell(
    session: AsyncSession, words: list[str], dishes: Sequence[Dish]
) -> tuple[list[str], list[str]]:
    """The words as the menu writes them, and a note for each one that was changed."""
    in_view = " ".join({f"{d.name} {d.restaurant.name} {d.restaurant.cuisine}" for d in dishes})
    if all(_count([w], in_view) for w in words):
        return words, []
    # Every city's menu, so a typo for food this city lacks isn't turned into some other food.
    names = await session.scalars(select(Dish.name).distinct())
    menu = {w for w in re.findall(r"\w+", " ".join([*names, *Cuisine]).lower()) if len(w) > 2}
    restaurants = await session.scalars(select(Restaurant.name))
    known = menu | set(re.findall(r"\w+", " ".join(restaurants).lower()))
    fixed = {w: respell(w, known, menu) for w in words}
    notes = [f"Read {w!r} as {new!r}." for w, new in fixed.items() if new != w]
    return list(dict.fromkeys(" ".join(fixed.values()).split())), notes


async def search_restaurants(
    session: AsyncSession, user: User, filters: SearchFilters
) -> SearchResult:
    """Restaurants in the user's city that have at least one safe dish passing every filter."""
    profile = user.profile
    notes = []
    words, lowest, highest = split_taste(search_words(filters.query))
    # A spice filter sent by the caller wins over a taste word in the query.
    if (lowest or highest) and filters.min_spice is None and filters.max_spice is None:
        filters = replace(filters, min_spice=lowest, max_spice=highest)
        notes.append(
            f"Showing spice level {lowest} or more."
            if lowest
            else f"Showing spice level {highest} or less."
        )
    query = (
        select(Dish)
        .join(Dish.restaurant)
        .options(contains_eager(Dish.restaurant))
        .where(Restaurant.city == profile.city)
    )
    if filters.cuisine:
        query = query.where(Restaurant.cuisine == filters.cuisine)
    if filters.min_rating is not None:
        query = query.where(Restaurant.rating >= filters.min_rating)
    if filters.veg_only:
        query = query.where(Dish.veg_type == VegType.VEG)
    if filters.max_price is not None:
        query = query.where(Dish.price <= filters.max_price)
    if filters.min_spice is not None:
        query = query.where(Dish.spice_level >= filters.min_spice)
    if filters.max_spice is not None:
        query = query.where(Dish.spice_level <= filters.max_spice)

    # A city holds about 500 dishes, so the per-user rules run here rather than in SQL.
    dishes = (await session.scalars(query)).all()
    words, respelled = await _respell(session, words, dishes)
    notes += respelled
    blocked_exact = 0
    candidates: list[tuple[Score, Dish]] = []
    for dish in dishes:
        score = _score(words, dish)
        if words and score.words_matched == 0:
            continue
        if filters.open_only and not is_accepting(dish.restaurant):
            continue
        eta = dish_eta(profile, dish.restaurant, dish.prep_minutes)
        if filters.max_eta_minutes is not None and eta > filters.max_eta_minutes:
            continue
        if dish_violations(profile, dish) or set(filters.exclude_allergens) & set(dish.allergens):
            blocked_exact += score == Score(len(words), True)
            continue
        candidates.append((score, dish))

    match = "none"
    if candidates:
        best = max(score for score, _ in candidates)
        candidates = [c for c in candidates if c[0] == best]
        match = "exact" if best.words_matched == len(words) else "partial"

    by_restaurant: dict[str, list[Dish]] = {}
    for _, dish in candidates:
        by_restaurant.setdefault(dish.restaurant_id, []).append(dish)

    hits = []
    for matching in by_restaurant.values():
        restaurant = matching[0].restaurant
        matching.sort(key=lambda d: (-_count(words, d.name), -d.rating, d.price, d.id))
        if filters.sort_by is SortBy.PRICE:
            matching.sort(key=lambda d: d.price)
        elif filters.sort_by is SortBy.ETA:
            matching.sort(key=lambda d: d.prep_minutes)
        hits.append(
            SearchHit(
                restaurant=restaurant_out(profile, restaurant),
                fastest_eta_minutes=dish_eta(
                    profile, restaurant, min(d.prep_minutes for d in matching)
                ),
                matching_dish_count=len(matching),
                top_dishes=[dish_out(profile, restaurant, d) for d in matching[:TOP_DISHES]],
            )
        )

    sort_keys = {
        SortBy.RELEVANCE: lambda h: (
            -_count(words, h.top_dishes[0].name),
            -h.restaurant.rating,
            h.fastest_eta_minutes,
        ),
        SortBy.RATING: lambda h: (-h.restaurant.rating, h.fastest_eta_minutes),
        SortBy.ETA: lambda h: (h.fastest_eta_minutes, -h.restaurant.rating),
        SortBy.PRICE: lambda h: (min(d.price for d in h.top_dishes), -h.restaurant.rating),
    }
    # Closed restaurants stay visible, so an agent can say "that one is closed", but come last.
    hits.sort(key=lambda h: (not h.restaurant.is_open, *sort_keys[filters.sort_by](h)))

    if match == "partial":
        notes.append(f"Nothing matches all of {filters.query!r}. These are the closest results.")
    elif match == "none":
        notes.append(f"Nothing in {profile.city} matches these filters.")
    if match != "exact" and blocked_exact:
        notes.append(
            f"{blocked_exact} dishes do match but were left out because they conflict with "
            "the user's diet or allergies."
        )
    return SearchResult(
        results=hits[: filters.limit],
        total_restaurants=len(hits),
        match=match,
        note=" ".join(notes) or None,
    )


async def get_menu(session: AsyncSession, user: User, restaurant_id: str) -> Menu:
    restaurant = await session.get(
        Restaurant, restaurant_id.strip().upper(), options=[selectinload(Restaurant.dishes)]
    )
    if restaurant is None:
        raise TwiggyError(ErrorCode.NOT_FOUND, f"There is no restaurant {restaurant_id}")
    dishes = [dish_out(user.profile, restaurant, d) for d in restaurant.dishes]
    dishes.sort(key=lambda d: (not d.allowed, d.dish_id))
    return Menu(
        restaurant=restaurant_out(user.profile, restaurant),
        dishes=dishes,
        allowed_count=sum(d.allowed for d in dishes),
    )
