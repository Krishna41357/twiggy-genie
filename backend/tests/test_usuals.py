"""Preference memory, worked out from real orders."""

from sqlalchemy import update

from app.db import session_scope
from app.enums import Allergen
from app.models import Dish, Restaurant
from tests.helpers import find_dish
from tests.test_genie import chat  # noqa: F401


async def order(user, *lines):
    for dish, quantity in lines:
        await user.call("add_to_cart", dish_id=dish.id, quantity=quantity)
    preview = await user.call("preview_order")
    return await user.call("place_order", confirmation_id=preview["confirmation_id"])


async def usuals(http, user):
    return (await http.get("/api/usuals", headers=user.headers)).json()


async def two_dishes():
    first = await find_dish()
    second = await find_dish(Dish.restaurant_id == first.restaurant_id, Dish.id != first.id)
    elsewhere = await find_dish(Dish.restaurant_id != first.restaurant_id)
    return first, second, elsewhere


async def test_usual_is_the_most_repeated_meal(http, shopper):
    user = await shopper(budget=50_000)
    first, second, elsewhere = await two_dishes()
    assert await usuals(http, user) == []
    await order(user, (first, 2), (second, 1))
    await order(user, (first, 2), (second, 1))
    await order(user, (second, 1))  # the latest, but not the most common
    await order(user, (elsewhere, 1))

    top, other = await usuals(http, user)
    assert top["restaurant_id"] == first.restaurant_id
    assert {i["dish_id"]: i["quantity"] for i in top["items"]} == {first.id: 2, second.id: 1}
    assert top["times_ordered"] == 2
    assert top["total"] == first.price * 2 + second.price
    assert top["problem"] is None
    assert other["restaurant_id"] == elsewhere.restaurant_id


async def test_cancelled_orders_and_other_users_do_not_count(http, shopper):
    user, stranger = await shopper(), await shopper()
    placed = await order(user, (await find_dish(), 1))
    assert await usuals(http, stranger) == []
    await user.call("cancel_order", order_id=placed["order_id"])
    assert await usuals(http, user) == []


async def test_usual_is_checked_against_today(http, shopper):
    user = await shopper()
    dish = await find_dish(Dish.allergens.contains([Allergen.DAIRY]))
    await order(user, (dish, 1))

    async with session_scope() as session:
        await session.execute(update(Dish).where(Dish.id == dish.id).values(price=dish.price + 7))
    try:
        assert (await usuals(http, user))[0]["total"] == dish.price + 7
    finally:
        async with session_scope() as session:
            await session.execute(update(Dish).where(Dish.id == dish.id).values(price=dish.price))

    place = update(Restaurant).where(Restaurant.id == dish.restaurant_id)
    async with session_scope() as session:
        await session.execute(place.values(is_open=False))
    try:
        assert "is closed" in (await usuals(http, user))[0]["problem"]
    finally:
        async with session_scope() as session:
            await session.execute(place.values(is_open=True))

    profile = {"diet": "nonveg", "allergens": ["dairy"], "city": "Bengaluru"}
    await http.put("/api/me/profile", json=profile, headers=user.headers)
    assert "allergy list" in (await usuals(http, user))[0]["problem"]


async def test_genie_is_told_the_usual(chat):  # noqa: F811
    c = await chat(budget=50_000)
    dish, _, _ = await two_dishes()
    for _ in range(4):  # one more than the past orders Genie is shown
        await order(c.user, (dish, 2))
    add = ("add_to_cart", {"dish_id": dish.id, "quantity": 2})
    await c.say("my usual", [add, ("preview_order", {})])
    prompt = c.model.prompts[0][0].content
    assert f"(ordered 4x): 2 x {dish.name} [{dish.id}]; available" in prompt
    assert c.cards == ["preview"]
    assert len(await c.orders()) == 4  # still waits for a yes
