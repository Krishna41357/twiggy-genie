"""Suggestions for the time of day and the weather."""

import json
from datetime import datetime
from types import SimpleNamespace

import httpx2
import pytest

from app.agent.limits import read_limit
from app.agent.replies import Reply, read_reply
from app.config import get_settings
from app.db import session_scope
from app.enums import City, DishLabel
from app.guardrails.rules import IST
from app.models import Dish, Restaurant
from app.security import user_from_token
from app.seed import DATA_DIR
from app.services import weather
from app.services.catalog import SearchFilters, search_restaurants
from app.services.suggestions import LABELS, part_of_day, plain_name, suggest
from app.services.weather import Weather

COLD, HOT, RAIN, MILD = (
    Weather(12, False),
    Weather(38, False),
    Weather(27, True),
    Weather(26, False),
)
MOMENTS = [(hour, w) for hour in (8, 13, 17, 21, 1) for w in (COLD, HOT, RAIN, MILD, None)]


def at(hour, minute=0):
    return datetime(2026, 12, 26, hour, minute, tzinfo=IST)


async def suggestions(user, hour, sky=None):
    async with session_scope() as session:
        return await suggest(session, await user_from_token(session, user.token), at(hour), sky)


def test_every_dish_on_the_menu_has_labels():
    rows = json.loads((DATA_DIR / "dishes.json").read_text("utf-8"))
    assert {plain_name(row["name"]) for row in rows} == set(LABELS)
    names = [row["name"] for row in json.loads((DATA_DIR / "dish_labels.json").read_text("utf-8"))]
    assert len(names) == len(set(names))


@pytest.mark.parametrize(
    ("hour", "minute", "label"),
    [
        (4, 59, "late_night"),
        (5, 0, "breakfast"),
        (10, 59, "breakfast"),
        (11, 0, "lunch"),
        (16, 0, "snacks"),
        (19, 0, "dinner"),
        (22, 59, "dinner"),
        (23, 0, "late_night"),
        (0, 0, "late_night"),
    ],
)
def test_part_of_day(hour, minute, label):
    assert part_of_day(at(hour, minute)) == label


def test_weather_labels():
    assert Weather(35, False).label == DishLabel.HOT
    assert Weather(18, False).label == DishLabel.COLD
    assert Weather(18.1, False).label is Weather(34.9, False).label is None
    assert Weather(40, True).label == DishLabel.RAINY


@pytest.mark.parametrize("city", list(City))
@pytest.mark.parametrize(
    "profile",
    [
        {"diet": "jain", "allergens": ["dairy"], "budget": 300},
        {"diet": "veg", "allergens": ["peanut", "gluten"], "budget": 250},
        {"diet": "eggetarian", "allergens": ["soy", "tree_nut"], "budget": 400},
        {"diet": "nonveg", "allergens": ["shellfish", "sesame"], "budget": 500},
    ],
)
async def test_always_safe_open_and_within_budget(shopper, city, profile):
    user = await shopper(city=city, **profile)
    for hour, sky in MOMENTS:
        found = (await suggestions(user, hour, sky)).dishes
        assert len({plain_name(d.name) for d in found}) == len(found) == 3
        async with session_scope() as session:
            for item in found:
                dish = await session.get_one(Dish, item.dish_id)
                restaurant = await session.get_one(Restaurant, dish.restaurant_id)
                assert restaurant.is_open and restaurant.city == city
                assert dish.price <= profile["budget"]
                assert not set(dish.allergens) & set(profile["allergens"])
                assert dish.veg_type in {
                    "jain": {"veg"},
                    "veg": {"veg"},
                    "eggetarian": {"veg", "egg"},
                }.get(profile["diet"], {"veg", "egg", "nonveg"})
                assert dish.jain_friendly or profile["diet"] != "jain"


async def test_dishes_that_suit_both_come_first(shopper):
    user = await shopper(city="Pune")
    rainy = await suggestions(user, 17, RAIN)
    assert (rainy.part_of_day, rainy.weather) == ("snacks", "rainy")
    assert all(d.suits == ["snacks", "rainy"] for d in rainy.dishes)
    assert {d.name for d in rainy.dishes} != {
        d.name for d in (await suggestions(user, 17, HOT)).dishes
    }
    time_only = await suggestions(user, 17)
    assert time_only.feels_like is None
    assert all(d.suits == ["snacks"] for d in time_only.dishes)


async def test_few_matches_are_filled_without_claiming_they_suit(shopper):
    """In Delhi, the only Jain-friendly dish labelled for breakfast is Sprouts Chaat."""
    user = await shopper(diet="jain", city="Delhi")
    found = (await suggestions(user, 8)).dishes
    assert len(found) == 3
    for dish in found:
        assert ("breakfast" in dish.suits) == ("breakfast" in LABELS[plain_name(dish.name)])
    assert any(not d.suits for d in found)


async def test_nothing_fits_the_budget(shopper):
    assert (await suggestions(await shopper(budget=1), 13)).dishes == []


async def test_the_button_message_finds_that_dish(shopper):
    """Tapping sends "Order X from Y". It must find the dish and never read as a limit or a yes."""
    for city in City:
        user = await shopper(city=city)
        for hour, sky in MOMENTS:
            for item in (await suggestions(user, hour, sky)).dishes:
                message = f"Order {item.name} from {item.restaurant_name}"
                assert read_limit(message) is None and read_reply(message) is Reply.OTHER
                async with session_scope() as session:
                    found = await search_restaurants(
                        session,
                        await user_from_token(session, user.token),
                        SearchFilters(query=f"{item.name} {item.restaurant_name}"),
                    )
                assert found.match == "exact"
                assert item.dish_id in [d.dish_id for d in found.results[0].top_dishes]


async def test_endpoint_works_without_weather_and_needs_a_login(http, shopper):
    user = await shopper()
    body = (await http.get("/api/suggestions", headers=user.headers)).json()
    assert body["weather"] is None and len(body["dishes"]) == 3
    assert (await http.get("/api/suggestions")).status_code == 401


# ---------- The weather service ----------


@pytest.fixture
def service(monkeypatch):
    """A stand-in for Open-Meteo. Returns the requests made; set `answer` to change the reply."""

    fake = SimpleNamespace(requests=[], answer=None)

    def handle(request):
        fake.requests.append(request)
        if isinstance(fake.answer, Exception):
            raise fake.answer
        return fake.answer

    client = httpx2.AsyncClient
    transport = httpx2.MockTransport(handle)
    monkeypatch.setattr(weather.httpx2, "AsyncClient", lambda: client(transport=transport))
    monkeypatch.setattr(get_settings(), "weather_url", "https://weather.test/v1/forecast")
    monkeypatch.setattr(weather, "_saved", {})
    monkeypatch.setattr(weather, "_fresh_until", 0.0)
    return fake


def place(feels_like=25.0, rain=0.0, code=0):
    return {
        "current": {"apparent_temperature": feels_like, "precipitation": rain, "weather_code": code}
    }


async def test_one_request_covers_every_city_and_is_kept(service):
    places = [place(), place(36), place(10), place(rain=0.4), place(code=61), place()]
    service.answer = httpx2.Response(200, json=places)
    labels = [(await weather.current_weather(city)) for city in weather.CITY_CENTRES]
    assert [w.label for w in labels] == [None, "hot", "cold", "rainy", "rainy", None]
    assert len(service.requests) == 1
    assert service.requests[0].url.params["latitude"].count(",") == 5


@pytest.mark.parametrize(
    "answer",
    [
        httpx2.Response(429, json={"error": True, "reason": "limit exceeded"}),
        httpx2.Response(200, text="not json"),
        httpx2.Response(200, json=[place()]),  # too few cities
        httpx2.Response(200, json={"current": {}}),
        httpx2.ConnectError("down"),
        httpx2.ReadTimeout("slow"),
    ],
)
async def test_a_weather_failure_is_quiet_and_not_retried_at_once(service, answer):
    service.answer = answer
    assert await weather.current_weather(City.DELHI) is None
    assert await weather.current_weather(City.PUNE) is None
    assert len(service.requests) == 1
