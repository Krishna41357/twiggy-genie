"""Group orders: friends add from a link, and only the host can order."""

import asyncio
from datetime import timedelta

from sqlalchemy import update

from app.db import session_scope
from app.enums import Allergen, ErrorCode, VegType
from app.models import Dish, GroupOrder, utcnow
from tests.helpers import find_dish
from tests.test_genie import chat  # noqa: F401

NO_PEANUT = ~Dish.allergens.contains([Allergen.PEANUT])


class Friend:
    def __init__(self, http, group_id, key):
        self.http, self.url, self.headers = http, f"/api/join/{group_id}", {"X-Group-Key": key}

    async def put(self, dish_id, quantity=1):
        body = {"quantity": quantity}
        return await self.http.put(f"{self.url}/items/{dish_id}", json=body, headers=self.headers)

    async def page(self):
        return (await self.http.get(self.url, headers=self.headers)).json()


async def start(http, host, dish):
    await host.call("add_to_cart", dish_id=dish.id)
    response = await http.post("/api/group", headers=host.headers)
    assert response.status_code == 200, response.text
    return response.json()["group_id"]


async def join(http, group_id, name="Asha", diet="nonveg", allergens=()):
    body = {"name": name, "diet": diet, "allergens": list(allergens)}
    response = await http.post(f"/api/join/{group_id}", json=body)
    assert response.status_code == 201, response.text
    return Friend(http, group_id, response.json()["member_key"])


def code(response):
    return response.json()["error"]["code"]


async def test_group_order_end_to_end(http, shopper):
    host = await shopper(budget=50_000)
    dish = await find_dish()
    other = await find_dish(Dish.restaurant_id == dish.restaurant_id, Dish.id != dish.id)
    group_id = await start(http, host, dish)
    asha, ravi = await join(http, group_id), await join(http, group_id, "Ravi")
    assert (await asha.put(dish.id, 2)).status_code == 200
    assert (await asha.put(other.id, 1)).status_code == 200
    assert (await ravi.put(other.id, 3)).status_code == 200
    assert (await ravi.put(other.id, 2)).status_code == 200  # sets, not adds

    preview = await host.call("preview_order")
    assert any("Friends added 5 items" in w for w in preview["warnings"])
    assert preview["cart"]["total"] == dish.price

    group = (await http.get("/api/group", headers=host.headers)).json()
    totals = {p["name"]: p["total"] for p in group["people"]}
    assert totals == {"Asha": dish.price * 2 + other.price, "Ravi": other.price * 2}

    cart = (await http.post("/api/group/close", headers=host.headers)).json()
    assert {i["dish_id"]: i["quantity"] for i in cart["items"]} == {dish.id: 3, other.id: 3}
    # The yes to the old cart doesn't cover the friends' dishes.
    await host.refused(
        ErrorCode.CART_CHANGED, "place_order", confirmation_id=preview["confirmation_id"]
    )
    preview = await host.call("preview_order")
    assert not any("Friends" in w for w in preview["warnings"])
    assert code(await asha.put(dish.id, 1)) == ErrorCode.GROUP_CLOSED
    assert code(await http.post("/api/group/close", headers=host.headers)) == ErrorCode.GROUP_CLOSED


async def test_each_friend_keeps_their_own_diet_and_allergies(http, shopper):
    host = await shopper()
    meat = await find_dish(Dish.veg_type == VegType.NONVEG, NO_PEANUT)
    group_id = await start(http, host, meat)
    veg = await join(http, group_id, "Veg", diet="veg")
    allergic = await join(http, group_id, "Allergic", allergens=meat.allergens or ["sesame"])
    assert code(await veg.put(meat.id)) == ErrorCode.DIET_CONFLICT
    if meat.allergens:
        assert code(await allergic.put(meat.id)) == ErrorCode.ALLERGEN_CONFLICT
    shown = {d["dish_id"]: d for d in (await veg.page())["dishes"]}
    assert not shown[meat.id]["allowed"]


async def test_hosts_allergy_blocks_a_dish_without_being_revealed(http, shopper):
    dairy = await find_dish(Dish.allergens.contains([Allergen.DAIRY]))
    safe = await find_dish(
        Dish.restaurant_id == dairy.restaurant_id, ~Dish.allergens.contains([Allergen.DAIRY])
    )
    host = await shopper(allergens=["dairy"])
    friend = await join(http, await start(http, host, safe))
    refusal = await friend.put(dairy.id)
    assert code(refusal) == ErrorCode.ALLERGEN_CONFLICT
    assert "dairy" not in refusal.text
    assert "dairy" not in (await http.get(friend.url)).text


async def test_only_the_right_people_get_in(http, shopper):
    host, stranger = await shopper(), await shopper()
    dish = await find_dish()
    elsewhere = await find_dish(Dish.restaurant_id != dish.restaurant_id)
    group_id = await start(http, host, dish)
    friend = await join(http, group_id)
    assert code(await friend.put(elsewhere.id)) == ErrorCode.NOT_FOUND
    assert code(await Friend(http, group_id, "guess").put(dish.id)) == ErrorCode.NOT_FOUND
    assert (await http.get("/api/join/grp_guess")).status_code == 404
    assert (await http.get(f"/api/join/{group_id}")).json()["dishes"] == []  # not joined
    assert (await http.get("/api/group", headers=stranger.headers)).json() is None
    refused = await http.post("/api/group/close", headers=stranger.headers)
    assert code(refused) == ErrorCode.GROUP_CLOSED
    # A friend's key is not a login.
    key = {"Authorization": f"Bearer {friend.headers['X-Group-Key']}"}
    assert (await http.get("/api/cart", headers=key)).status_code == 401


async def test_starting_needs_a_cart_and_gives_one_group(http, shopper):
    host = await shopper()
    refused = await http.post("/api/group", headers=host.headers)
    assert code(refused) == ErrorCode.CART_EMPTY
    group_id = await start(http, host, await find_dish())
    again = [http.post("/api/group", headers=host.headers) for _ in range(3)]
    assert {r.json()["group_id"] for r in await asyncio.gather(*again)} == {group_id}


async def test_limits_expiry_and_cancel(http, shopper):
    host = await shopper()
    dish = await find_dish()
    group_id = await start(http, host, dish)
    friend = await join(http, group_id)
    assert code(await friend.put(dish.id, 11)) == ErrorCode.QUANTITY_LIMIT
    blank = {"name": "  ", "diet": "veg"}
    assert (await http.post(f"/api/join/{group_id}", json=blank)).status_code == 422
    await friend.put(dish.id, 1)
    assert (await friend.put(dish.id, 0)).json()["group"]["total"] == 0
    refused = await http.post("/api/group/close", headers=host.headers)
    assert code(refused) == ErrorCode.CART_EMPTY

    async with session_scope() as session:
        past = utcnow() - timedelta(seconds=1)
        await session.execute(
            update(GroupOrder).where(GroupOrder.id == group_id).values(expires_at=past)
        )
    assert code(await friend.put(dish.id)) == ErrorCode.GROUP_CLOSED
    assert (await http.get("/api/group", headers=host.headers)).json() is None

    second = (await http.post("/api/group", headers=host.headers)).json()["group_id"]
    assert second != group_id
    friend = await join(http, second)
    assert (await http.delete("/api/group", headers=host.headers)).status_code == 204
    assert code(await friend.put(dish.id)) == ErrorCode.GROUP_CLOSED


async def test_a_refused_dish_closes_nothing(http, shopper):
    """The host moved to another restaurant, so the group stays open and the cart is untouched."""
    host = await shopper()
    dish = await find_dish()
    elsewhere = await find_dish(Dish.restaurant_id != dish.restaurant_id)
    friend = await join(http, await start(http, host, dish))
    await friend.put(dish.id)
    await host.call("add_to_cart", dish_id=elsewhere.id, replace_cart=True)
    refused = await http.post("/api/group/close", headers=host.headers)
    assert code(refused) == ErrorCode.DIFFERENT_RESTAURANT
    assert (await friend.put(dish.id, 2)).status_code == 200
    assert [i["dish_id"] for i in (await host.call("view_cart"))["items"]] == [elsewhere.id]


async def test_genie_explains_group_orders_only_when_asked(chat):  # noqa: F811
    c = await chat()
    await c.say("can my friends add to this order?", "Press Invite friends.")
    assert "Invite friends" in c.model.prompts[0][0].content
    await c.say("a dosa", "Sure.")
    assert "Invite friends" not in c.model.prompts[0][0].content
