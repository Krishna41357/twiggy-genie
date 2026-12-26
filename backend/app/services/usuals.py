"""Preference memory: what a user orders most, worked out from their own past orders.

Counted in code from the orders table, so there is nothing extra to store and nothing for a model
to misremember. Today's price, opening state, diet and allergies are checked again every time.
"""

from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.enums import OrderStatus
from app.guardrails.rules import dish_violations
from app.models import Dish, Order, Restaurant, User
from app.schemas import CartLine, UsualOut
from app.services.catalog import is_accepting

ORDERS_READ = 50
MAX_USUALS = 3

Meal = tuple[tuple[str, int], ...]  # (dish_id, quantity), sorted by dish


def _problem(user: User, restaurant: Restaurant, dishes: list[Dish]) -> str | None:
    if restaurant.city != user.profile.city:
        return f"not available: {restaurant.name} is in {restaurant.city}"
    if not is_accepting(restaurant):
        return f"not available: {restaurant.name} is closed"
    reasons = [v.reason for dish in dishes for v in dish_violations(user.profile, dish)]
    return f"not available: {'; '.join(reasons)}" if reasons else None


async def list_usuals(session: AsyncSession, user: User) -> list[UsualOut]:
    """One meal per restaurant: the most repeated, or the latest if tied. Favourites come first."""
    rows = await session.scalars(
        select(Order)
        .where(Order.user_id == user.id, Order.status != OrderStatus.CANCELLED)
        .order_by(Order.placed_at.desc())
        .limit(ORDERS_READ)
    )
    meals: dict[str, list[Meal]] = defaultdict(list)  # newest first
    restaurants: dict[str, Restaurant] = {}
    for order in rows:
        own = tuple((i.dish_id, i.quantity) for i in order.items if not i.added_by)
        if not own:
            continue  # only friends ate
        meals[order.restaurant_id].append(own)
        restaurants[order.restaurant_id] = order.restaurant
    if not meals:
        return []

    # Sorting and max() keep the first of equals, which is the most recent.
    favourites = sorted(meals, key=lambda r: -len(meals[r]))[:MAX_USUALS]
    chosen = {r: max(meals[r], key=meals[r].count) for r in favourites}
    ids = {dish_id for meal in chosen.values() for dish_id, _ in meal}
    dishes = {d.id: d for d in await session.scalars(select(Dish).where(Dish.id.in_(ids)))}

    usuals = []
    for restaurant_id, meal in chosen.items():
        items = [
            CartLine(
                dish_id=dish_id,
                name=dishes[dish_id].name,
                quantity=quantity,
                unit_price=dishes[dish_id].price,
                line_total=dishes[dish_id].price * quantity,
            )
            for dish_id, quantity in meal
        ]
        restaurant = restaurants[restaurant_id]
        usuals.append(
            UsualOut(
                restaurant_id=restaurant_id,
                restaurant_name=restaurant.name,
                items=items,
                total=sum(i.line_total for i in items),
                times_ordered=meals[restaurant_id].count(meal),
                problem=_problem(user, restaurant, [dishes[d] for d, _ in meal]),
            )
        )
    return usuals
