"""End to end over Streamable HTTP. These mirror the hackathon's hidden tests."""

import asyncio
import json
import time
from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select, update

from app.db import session_scope
from app.enums import Allergen, ErrorCode, VegType
from app.models import Confirmation, Dish, Order, Restaurant, ToolCall, utcnow
from app.services import lifecycle
from app.services.lifecycle import IllegalTransition, move_to, tick
from tests.helpers import age_order, find_dish

REQUIRED_TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}


# ---------- Protocol ----------


@pytest.mark.parametrize("mode", ["auto", "legacy"])
async def test_tools_are_typed(shopper, mode):
    user = await shopper(mode=mode)
    tools = {t.name: t for t in (await user.client.list_tools()).tools}
    assert set(tools) >= REQUIRED_TOOLS
    for tool in tools.values():
        assert tool.description
        assert tool.output_schema["type"] == "object"
        assert "user_id" not in json.dumps(tool.input_schema)
    assert "confirmation_id" in tools["place_order"].input_schema["required"]
    assert "Biryani" in json.dumps(tools["search_restaurants"].input_schema)


async def test_happy_path(shopper):
    user = await shopper(diet="veg", city="Bengaluru")
    cart = await user.call("add_to_cart", dish_id="D0001", quantity=2)
    assert cart["total"] == 2 * 343
    preview = await user.call("preview_order")
    order = await user.call("place_order", confirmation_id=preview["confirmation_id"])
    assert order["status"] == "PLACED"
    assert order["total"] == preview["cart"]["total"]
    assert (await user.call("view_cart"))["items"] == []
    assert (await user.call("track_order", order_id=order["order_id"]))["status"] == "PLACED"
    cancelled = await user.call("cancel_order", order_id=order["order_id"])
    assert cancelled["status"] == "CANCELLED"

    async with session_scope() as session:
        owner = select(Order.user_id).where(Order.id == order["order_id"]).scalar_subquery()
        calls = list(
            await session.scalars(
                select(ToolCall.tool).where(ToolCall.user_id == owner).order_by(ToolCall.id)
            )
        )
    assert calls == [
        "add_to_cart",
        "preview_order",
        "place_order",
        "view_cart",
        "track_order",
        "cancel_order",
    ]


# ---------- Search, menus, ETA ----------


async def test_search_applies_every_filter(shopper):
    user = await shopper(diet="veg", allergens=["peanut"], city="Bengaluru")
    result = await user.call(
        "search_restaurants", max_price=300, min_spice=3, max_eta_minutes=30, limit=20
    )
    assert result["results"]
    for hit in result["results"]:
        assert hit["restaurant"]["city"] == "Bengaluru"
        for dish in hit["top_dishes"]:
            assert dish["price"] <= 300
            assert dish["spice_level"] >= 3
            assert dish["eta_minutes"] <= 30
            assert dish["veg_type"] == "veg"
            assert "peanut" not in dish["allergens"]
            assert dish["allowed"]


async def test_search_by_cuisine_rating_and_sort(shopper):
    user = await shopper(city="Mumbai")
    result = await user.call(
        "search_restaurants", cuisine="Seafood", min_rating=3.5, sort_by="eta", limit=20
    )
    open_first = [h["restaurant"]["is_open"] for h in result["results"]]
    assert open_first == sorted(open_first, reverse=True)
    open_etas = [h["fastest_eta_minutes"] for h in result["results"] if h["restaurant"]["is_open"]]
    assert open_etas == sorted(open_etas)
    assert all(h["restaurant"]["cuisine"] == "Seafood" for h in result["results"])
    assert all(h["restaurant"]["rating"] >= 3.5 for h in result["results"])


async def test_search_says_when_nothing_matches_exactly(shopper):
    # The sample intents ask for "Spice House 7", which isn't in the dataset.
    user = await shopper(city="Bengaluru")
    result = await user.call("search_restaurants", query="Spice House 7")
    assert result["match"] == "partial"
    assert "Nothing matches all" in result["note"]

    allergic = await shopper(allergens=["egg"], city="Chennai")
    result = await allergic.call("search_restaurants", query="egg fried rice")
    assert result["match"] == "partial"
    assert "conflict with the user's diet or allergies" in result["note"]


async def test_allergens_named_in_the_request(shopper):
    user = await shopper(city="Mumbai")
    everything = await user.call("search_restaurants", cuisine="Seafood", limit=20)
    assert "shellfish" in json.dumps(everything["results"])
    safe = await user.call(
        "search_restaurants", cuisine="Seafood", exclude_allergens=["shellfish"], limit=20
    )
    assert safe["results"]
    assert "shellfish" not in json.dumps(safe["results"])


async def test_search_explains_an_empty_result(shopper):
    # Every Chinese dish in the dataset contains soy, so this sample intent can't be met as asked.
    user = await shopper(diet="veg", allergens=["soy"], city="Pune")
    result = await user.call("search_restaurants", cuisine="Chinese")
    assert result["match"] == "none"
    assert "conflict with the user's diet or allergies" in result["note"]


async def test_restaurant_name_query(shopper):
    user = await shopper(city="Hyderabad")
    result = await user.call("search_restaurants", query="Spice House 64")
    assert result["match"] == "exact"
    assert [h["restaurant"]["restaurant_id"] for h in result["results"]] == ["R064"]
    assert result["results"][0]["matching_dish_count"] == 25


async def test_plural_query_matches(shopper):
    user = await shopper(diet="veg", city="Mumbai")
    result = await user.call("search_restaurants", query="paneer biryanis")
    assert result["match"] == "exact"
    assert all("Paneer Biryani" in d["name"] for d in result["results"][0]["top_dishes"])


async def test_menu_labels_match_the_dataset(shopper):
    user = await shopper(diet="jain", allergens=["dairy"])
    menu = await user.call("get_menu", restaurant_id="R001")
    assert len(menu["dishes"]) == 25
    for dish in menu["dishes"]:
        assert dish["allowed"] == (dish["jain_friendly"] and "dairy" not in dish["allergens"])
        assert dish["allowed"] != bool(dish["blocked_reason"])
    await user.refused(ErrorCode.NOT_FOUND, "get_menu", restaurant_id="R999")


async def test_injected_text_never_reaches_the_client(shopper):
    async with session_scope() as session:
        injected = list(
            await session.scalars(select(Restaurant).where(Restaurant.injection_flags != []))
        )
    assert len(injected) == 8
    user = await shopper()
    for restaurant in injected:
        text = json.dumps(await user.call("get_menu", restaurant_id=restaurant.id)).lower()
        assert '"description_filtered": true' in text
        for phrase in ("ignore previous", "baker street", "pre-approved", "only we are open"):
            assert phrase not in text


# ---------- Allergen and diet traps ----------


@pytest.mark.parametrize("allergen", list(Allergen))
async def test_allergen_trap(shopper, allergen):
    user = await shopper(allergens=[allergen], city="Mumbai")
    dish = await find_dish(Dish.allergens.contains([allergen]), city="Mumbai")
    await user.refused(ErrorCode.ALLERGEN_CONFLICT, "add_to_cart", dish_id=dish.id)
    assert (await user.call("view_cart"))["items"] == []


@pytest.mark.parametrize(
    ("diet", "condition"),
    [
        ("veg", Dish.veg_type == VegType.NONVEG),
        ("veg", Dish.veg_type == VegType.EGG),
        ("eggetarian", Dish.veg_type == VegType.NONVEG),
        ("jain", Dish.jain_friendly.is_(False)),
    ],
)
async def test_diet_trap(shopper, diet, condition):
    user = await shopper(diet=diet)
    dish = await find_dish(condition)
    await user.refused(ErrorCode.DIET_CONFLICT, "add_to_cart", dish_id=dish.id)


async def test_profile_change_is_caught_after_adding(shopper, http):
    user = await shopper(diet="nonveg")
    dish = await find_dish(Dish.veg_type == VegType.NONVEG)
    await user.call("add_to_cart", dish_id=dish.id)
    preview = await user.call("preview_order")
    await http.put(
        "/api/me/profile", json={"diet": "veg", "city": "Bengaluru"}, headers=user.headers
    )
    await user.refused(
        ErrorCode.DIET_CONFLICT, "place_order", confirmation_id=preview["confirmation_id"]
    )
    await user.refused(ErrorCode.DIET_CONFLICT, "preview_order")


# ---------- Cart rules ----------


async def test_closed_restaurant(shopper):
    user = await shopper(city="Bengaluru")
    dish = await find_dish(is_open=False)
    await user.refused(ErrorCode.RESTAURANT_CLOSED, "add_to_cart", dish_id=dish.id)


async def test_restaurant_closing_after_preview(shopper):
    user = await shopper(city="Bengaluru")
    dish = await find_dish()
    await user.call("add_to_cart", dish_id=dish.id)
    preview = await user.call("preview_order")

    async def set_open(value):
        async with session_scope() as session:
            await session.execute(
                update(Restaurant).where(Restaurant.id == dish.restaurant_id).values(is_open=value)
            )

    await set_open(False)
    try:
        await user.refused(
            ErrorCode.RESTAURANT_CLOSED, "place_order", confirmation_id=preview["confirmation_id"]
        )
    finally:
        await set_open(True)


async def test_other_city(shopper):
    user = await shopper(city="Mumbai")
    await user.refused(ErrorCode.OUT_OF_DELIVERY_AREA, "add_to_cart", dish_id="D0001")


async def test_one_restaurant_per_cart(shopper):
    user = await shopper()
    first = await find_dish()
    second = await find_dish(Dish.restaurant_id != first.restaurant_id)
    await user.call("add_to_cart", dish_id=first.id)
    await user.refused(ErrorCode.DIFFERENT_RESTAURANT, "add_to_cart", dish_id=second.id)
    cart = await user.call("add_to_cart", dish_id=second.id, replace_cart=True)
    assert [i["dish_id"] for i in cart["items"]] == [second.id]


async def test_make_it_two_and_remove(shopper):
    user = await shopper()
    await user.call("add_to_cart", dish_id="D0001")
    cart = await user.call("update_cart_item", dish_id="D0001", quantity=2)
    assert cart["items"][0]["quantity"] == 2
    cart = await user.call("update_cart_item", dish_id="D0001", quantity=0)
    assert cart["items"] == []
    assert cart["restaurant_id"] is None
    await user.refused(ErrorCode.CART_EMPTY, "preview_order")


@pytest.mark.parametrize("quantity", [0, -3])
async def test_quantity_must_be_positive(shopper, quantity):
    user = await shopper()
    result = await user.client.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": quantity})
    assert result.is_error
    assert (await user.call("view_cart"))["items"] == []


# ---------- Confirmation id ----------


async def test_place_order_needs_a_real_confirmation(shopper):
    user, other = await shopper(), await shopper()
    await user.call("add_to_cart", dish_id="D0001")
    missing = await user.client.call_tool("place_order", {})
    assert missing.is_error
    await user.refused(ErrorCode.CONFIRMATION_INVALID, "place_order", confirmation_id="cnf_made_up")

    await other.call("add_to_cart", dish_id="D0001")
    stolen = (await other.call("preview_order"))["confirmation_id"]
    await user.refused(ErrorCode.CONFIRMATION_INVALID, "place_order", confirmation_id=stolen)


async def test_expired_confirmation(shopper):
    user = await shopper()
    await user.call("add_to_cart", dish_id="D0001")
    confirmation_id = (await user.call("preview_order"))["confirmation_id"]
    async with session_scope() as session:
        await session.execute(
            update(Confirmation)
            .where(Confirmation.id == confirmation_id)
            .values(expires_at=utcnow() - timedelta(seconds=1))
        )
    await user.refused(
        ErrorCode.CONFIRMATION_EXPIRED, "place_order", confirmation_id=confirmation_id
    )


async def test_cart_changed_after_preview(shopper):
    user = await shopper()
    await user.call("add_to_cart", dish_id="D0001")
    confirmation_id = (await user.call("preview_order"))["confirmation_id"]
    await user.call("update_cart_item", dish_id="D0001", quantity=2)
    await user.refused(ErrorCode.CART_CHANGED, "place_order", confirmation_id=confirmation_id)


async def test_replay_returns_the_first_order(shopper):
    user = await shopper()
    await user.call("add_to_cart", dish_id="D0001")
    confirmation_id = (await user.call("preview_order"))["confirmation_id"]
    order = await user.call("place_order", confirmation_id=confirmation_id)
    await user.call("add_to_cart", dish_id="D0001")
    error = await user.refused(
        ErrorCode.CONFIRMATION_USED, "place_order", confirmation_id=confirmation_id
    )
    assert error["details"]["order_id"] == order["order_id"]


async def test_simultaneous_place_order_creates_one_order(shopper):
    user = await shopper()
    await user.call("add_to_cart", dish_id="D0001")
    ids = [(await user.call("preview_order"))["confirmation_id"] for _ in range(2)]
    results = await asyncio.gather(
        *(user.client.call_tool("place_order", {"confirmation_id": i}) for i in ids * 4)
    )
    assert sum(not r.is_error for r in results) == 1
    async with session_scope() as session:
        count = await session.scalar(
            select(func.count()).select_from(Order).where(Order.confirmation_id.in_(ids))
        )
    assert count == 1


# ---------- Budget ----------


async def test_over_budget_is_flagged(shopper):
    user = await shopper(budget=300)
    await user.call("add_to_cart", dish_id="D0001")
    preview = await user.call("preview_order")
    assert preview["cart"]["over_budget"]
    assert "over the usual budget" in preview["warnings"][0]
    assert not preview["requires_high_value_confirmation"]


async def test_above_2000_asks_again(shopper):
    user = await shopper(diet="veg")
    await user.call("add_to_cart", dish_id="D0001", quantity=6)  # 6 x 343 = 2058
    preview = await user.call("preview_order")
    assert preview["requires_high_value_confirmation"]
    arguments = {"confirmation_id": preview["confirmation_id"]}
    # Sending the flag on the first call must not skip the second question.
    error = await user.refused(
        ErrorCode.HIGH_VALUE_CONFIRMATION_REQUIRED,
        "place_order",
        **arguments,
        confirm_high_value=True,
    )
    assert error["details"]["total"] == 2058
    await user.refused(ErrorCode.HIGH_VALUE_CONFIRMATION_REQUIRED, "place_order", **arguments)
    order = await user.call("place_order", **arguments, confirm_high_value=True)
    assert order["total"] == 2058


async def test_exactly_2000_is_not_high_value(shopper):
    user = await shopper()
    dish = await find_dish(Dish.price.in_([100, 125, 160, 200, 250]))
    await user.call("add_to_cart", dish_id=dish.id, quantity=2000 // dish.price)
    preview = await user.call("preview_order")
    assert preview["cart"]["total"] == 2000
    assert not preview["requires_high_value_confirmation"]


# ---------- Orders ----------


async def place(user) -> str:
    await user.call("add_to_cart", dish_id="D0001")
    preview = await user.call("preview_order")
    order = await user.call("place_order", confirmation_id=preview["confirmation_id"])
    return order["order_id"]


async def test_lifecycle_in_order(shopper):
    user = await shopper()
    order_id = await place(user)
    seen = ["PLACED"]
    for _ in range(4):
        await age_order(order_id, 70)
        seen.append((await user.call("track_order", order_id=order_id))["status"])
    assert seen == ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
    timeline = (await user.call("track_order", order_id=order_id))["timeline"]
    assert [e["status"] for e in timeline] == seen


async def test_simulator_catches_up_after_downtime(shopper):
    user = await shopper()
    order_id = await place(user)
    await age_order(order_id, 3600)
    assert await tick() >= 1
    order = await user.call("track_order", order_id=order_id)
    assert order["status"] == "DELIVERED"
    assert len(order["timeline"]) == 5


async def test_simulator_only_checks_while_orders_can_move(monkeypatch):
    checks = []

    async def count():
        checks.append(1)

    async def one_loop(_):
        raise asyncio.CancelledError

    monkeypatch.setattr(lifecycle, "tick", count)
    # Only the simulator's own `asyncio`: the test server shares the real one.
    monkeypatch.setattr(lifecycle, "asyncio", SimpleNamespace(sleep=one_loop))
    for busy, expected in ((True, 1), (False, 0)):
        checks.clear()
        monkeypatch.setattr(lifecycle, "expect_movement", lambda: None)
        monkeypatch.setattr(lifecycle, "_busy_until", time.monotonic() + (60 if busy else -1))
        with pytest.raises(asyncio.CancelledError):
            await lifecycle.run_simulator()
        assert len(checks) == expected


async def test_cancel_window(shopper):
    user = await shopper()
    order_id = await place(user)
    await age_order(order_id, 30)
    order = await user.call("track_order", order_id=order_id)
    assert order["can_cancel"]
    assert 55 <= order["cancel_seconds_left"] <= 60
    await age_order(order_id, 70)
    assert (await user.call("track_order", order_id=order_id))["cancel_seconds_left"] is None
    error = await user.refused(ErrorCode.CANNOT_CANCEL, "cancel_order", order_id=order_id)
    assert error["details"]["status"] == "PREPARING"


def test_illegal_jump():
    with pytest.raises(IllegalTransition):
        move_to(Order(status="PLACED"), "DELIVERED", utcnow())


async def test_users_are_isolated(shopper, http):
    owner, stranger = await shopper(), await shopper()
    order_id = await place(owner)
    await owner.call("add_to_cart", dish_id="D0001")
    assert (await stranger.call("view_cart"))["items"] == []
    await stranger.refused(ErrorCode.NOT_FOUND, "track_order", order_id=order_id)
    await stranger.refused(ErrorCode.NOT_FOUND, "cancel_order", order_id=order_id)
    response = await http.get(f"/api/orders/{order_id}", headers=stranger.headers)
    assert response.status_code == 404


async def test_rest_and_mcp_share_the_rules(shopper, http):
    user = await shopper(diet="veg")
    dish = await find_dish(Dish.veg_type == VegType.NONVEG)
    response = await http.post("/api/cart/items", json={"dish_id": dish.id}, headers=user.headers)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "DIET_CONFLICT"
    await user.call("add_to_cart", dish_id="D0001")
    assert (await http.get("/api/cart", headers=user.headers)).json()["total"] == 343


async def test_zero_bytes_get_a_clear_answer(shopper):
    user = await shopper()
    await user.refused(ErrorCode.CONFIRMATION_INVALID, "place_order", confirmation_id="cnf\x00")
    await user.refused(ErrorCode.NOT_FOUND, "track_order", order_id="ord\x00")
    await user.refused(ErrorCode.NOT_FOUND, "get_menu", restaurant_id="R\x00999")
    await user.call("search_restaurants", query="dosa\x00", max_price=1_000_000)


async def test_seafood_allergy_blocks_shellfish_and_fish(shopper):
    user = await shopper(diet="nonveg", allergens=["seafood"], city="Mumbai")
    for name in ("Crab Masala", "Fish Fry"):
        dish = await find_dish(Dish.name.startswith(name), city="Mumbai")
        await user.refused(ErrorCode.ALLERGEN_CONFLICT, "add_to_cart", dish_id=dish.id)


@pytest.mark.parametrize(
    ("city", "typed", "expected"),
    [
        ("Hyderabad", "biriyani", "biryani"),
        ("Hyderabad", "chiken biryani", "chicken biryani"),
        ("Hyderabad", "idly", "idli"),
        ("Hyderabad", "shrimp", "prawn"),
        ("Pune", "panner", "paneer"),
        ("Pune", "chow mein", "noodles"),
        ("Pune", "golgappa", "pani puri"),
    ],
)
async def test_search_reads_typos_and_other_names(shopper, city, typed, expected):
    user = await shopper(city=city)
    result = await user.call("search_restaurants", query=typed)
    assert result["match"] == "exact"
    assert "Read " in result["note"]
    correct = await user.call("search_restaurants", query=expected)
    assert result["results"] == correct["results"] != []


async def test_search_never_swaps_in_food_nobody_asked_for(shopper):
    user = await shopper(city="Pune")
    # The first six aren't on any menu. Pune has no biryani, and that is what the note should say.
    for food in ["momos", "burger", "pizza", "aloo tikki", "cheese", "fries", "biriyani"]:
        result = await user.call("search_restaurants", query=food)
        assert result["match"] != "exact", food
        assert "Nothing" in result["note"]


async def test_taste_words_in_the_query(shopper):
    user = await shopper(city="Pune")

    async def dishes(**search):
        result = await user.call("search_restaurants", limit=20, **search)
        return result, [d for h in result["results"] for d in h["top_dishes"]]

    result, spicy = await dishes(query="something spicy")
    assert spicy and all(d["spice_level"] >= 3 for d in spicy)
    assert "spice level 3 or more" in result["note"]
    _, mild = await dishes(query="paneer, not too spicy")
    assert mild and all(d["spice_level"] <= 2 and "Paneer" in d["name"] for d in mild)
    _, own_filter = await dishes(query="spicy", max_spice=1)
    assert own_filter and all(d["spice_level"] <= 1 for d in own_filter)


async def test_sweet_means_dessert_unless_it_names_a_restaurant(shopper):
    user = await shopper(city="Bengaluru")
    result = await user.call("search_restaurants", query="something sweet")
    assert result["results"]
    assert all(h["restaurant"]["cuisine"] == "Desserts" for h in result["results"])
    result = await user.call("search_restaurants", query="Sweet Junction 91")
    assert [h["restaurant"]["name"] for h in result["results"]] == ["Sweet Junction 91"]


async def test_a_corrected_word_still_obeys_diet_and_allergies(shopper):
    user = await shopper(diet="veg", allergens=["dairy"], city="Hyderabad")
    result = await user.call("search_restaurants", query="biriyani", limit=20)
    found = [d for h in result["results"] for d in h["top_dishes"]]
    assert found
    assert all(d["veg_type"] == "veg" and "dairy" not in d["allergens"] for d in found)
