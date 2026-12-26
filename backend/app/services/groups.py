"""Group orders: friends add dishes from a shared link, and only the host can order.

Everyone eats their own dishes, so each dish is checked against the person who adds it. Friends'
dishes are part of the host's cart at once, and ordering still needs the host's preview and yes. The
host's cart row is the lock for every change, so a dish can't slip in while the order is placed.
"""

import hashlib
import secrets
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.enums import ErrorCode, GroupStatus
from app.errors import TwiggyError
from app.guardrails.rules import dish_violations
from app.models import Dish, GroupItem, GroupMember, GroupOrder, Restaurant, User, utcnow
from app.schemas import (
    CartLine,
    CartOut,
    GroupDish,
    GroupOut,
    GroupPage,
    GroupPerson,
    JoinInput,
    JoinOut,
    split_allergens,
)
from app.services.cart import cart_out, check_restaurant, load_cart

MAX_MEMBERS = 20
MAX_DISHES_EACH = 10
MAX_QUANTITY_EACH = 10


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def group_out(group: GroupOrder) -> GroupOut:
    people = []
    for member in group.members:
        items = [
            CartLine(
                dish_id=i.dish_id,
                name=i.dish.name,
                quantity=i.quantity,
                unit_price=i.dish.price,
                line_total=i.dish.price * i.quantity,
            )
            for i in member.items
        ]
        total = sum(i.line_total for i in items)
        people.append(GroupPerson(name=member.name, items=items, total=total))
    expired = group.status is GroupStatus.OPEN and not group.is_open
    return GroupOut(
        group_id=group.id,
        restaurant_name=group.restaurant.name,
        status=GroupStatus.CLOSED if expired else group.status,
        expires_at=group.expires_at,
        people=people,
        total=sum(p.total for p in people),
    )


# ---------- The host ----------


async def current_group(session: AsyncSession, host: User) -> GroupOut | None:
    cart = await load_cart(session, host)
    return group_out(cart.group) if cart.group else None


async def start_group(
    session: AsyncSession, host: User, restaurant_id: str | None = None
) -> GroupOut:
    """Share the restaurant in the host's cart or, if the cart is empty, the one they picked.

    Returns the current group if it is still open.
    """
    cart = await load_cart(session, host, lock=True)  # so two clicks can't start two groups
    if cart.group and cart.group.is_open:
        return group_out(cart.group)
    if cart.group and any(m.items for m in cart.group.members):
        raise TwiggyError(ErrorCode.GROUP_CLOSED, "Order or remove the last group's dishes first")
    restaurant = cart.restaurant
    if not cart.items:
        if restaurant_id is None:
            raise TwiggyError(ErrorCode.CART_EMPTY, "Pick a restaurant for the group order")
        restaurant = await session.get(Restaurant, restaurant_id)
        if restaurant is None:
            raise TwiggyError(ErrorCode.NOT_FOUND, f"There is no restaurant {restaurant_id}")
    check_restaurant(host, restaurant)
    group = GroupOrder(
        host_id=host.id,
        restaurant_id=restaurant.id,
        expires_at=utcnow() + timedelta(hours=get_settings().group_order_hours),
    )
    session.add(group)
    await session.flush()
    cart.group_id = group.id
    cart.restaurant_id = restaurant.id
    await session.flush()
    return group_out((await load_cart(session, host)).group)


async def close_group(session: AsyncSession, host: User) -> GroupOut:
    """Stop taking dishes. The ones already added stay in the cart."""
    cart = await load_cart(session, host, lock=True)
    if cart.group is None:
        raise TwiggyError(ErrorCode.GROUP_CLOSED, "You have no group order")
    cart.group.status = GroupStatus.CLOSED
    return group_out(cart.group)


async def cancel_group(session: AsyncSession, host: User) -> CartOut:
    """Take every friend's dish out of the cart and end the group."""
    cart = await load_cart(session, host, lock=True)
    if cart.group:
        cart.group.status = GroupStatus.CANCELLED
        cart.group = None
        if not cart.items:
            cart.restaurant_id = None
        await session.flush()
    return cart_out(host, await load_cart(session, host))


async def remove_item(session: AsyncSession, host: User, name: str, dish_id: str) -> CartOut:
    """The host pays, so the host can take out any friend's dish."""
    cart = await load_cart(session, host, lock=True)
    member = next((m for m in cart.group.members if m.name == name), None) if cart.group else None
    line = next((i for i in member.items if i.dish_id == dish_id), None) if member else None
    if line is None:
        raise TwiggyError(ErrorCode.NOT_FOUND, "That dish is no longer in the cart")
    member.items.remove(line)
    await session.flush()
    return cart_out(host, await load_cart(session, host))


# ---------- Friends ----------


async def _group(session: AsyncSession, group_id: str) -> GroupOrder:
    group = await session.get(GroupOrder, group_id)
    if group is None:
        raise TwiggyError(ErrorCode.NOT_FOUND, "This group order link isn't valid")
    return group


async def _open_group(session: AsyncSession, group_id: str) -> GroupOrder:
    """The group as it is once the host's cart is locked, if it still takes dishes."""
    found = await _group(session, group_id)
    group = (await load_cart(session, found.host, lock=True)).group
    if group is None or group.id != group_id or not group.is_open:
        raise TwiggyError(ErrorCode.GROUP_CLOSED, "This group order is closed")
    return group


def _member(group: GroupOrder, key: str | None) -> GroupMember | None:
    hashed = _hash(key or "")
    return next((m for m in group.members if secrets.compare_digest(m.key_hash, hashed)), None)


def _blocked(member: GroupMember, dish: Dish) -> TwiggyError | None:
    violations = dish_violations(member, dish)
    if not violations:
        return None
    reasons = "; ".join(v.reason for v in violations)
    return TwiggyError(
        violations[0].code, f"This isn't suited to you, so you can't order it. {reasons}."
    )


async def _page(session: AsyncSession, group: GroupOrder, member: GroupMember | None) -> GroupPage:
    page = GroupPage(group=group_out(group))
    if member is None:
        return page
    page.my_name = member.name
    if member.other_allergens:
        page.warning = (
            f"The menu has no labels for {', '.join(member.other_allergens)}, so Twiggy can't "
            "promise these dishes are free of it."
        )
    if not group.is_open:
        return page
    mine = {i.dish_id: i.quantity for i in member.items}
    dishes = await session.scalars(
        select(Dish).where(Dish.restaurant_id == group.restaurant_id).order_by(Dish.id)
    )
    for dish in dishes:
        blocked = _blocked(member, dish)
        page.dishes.append(
            GroupDish(
                dish_id=dish.id,
                name=dish.name,
                veg_type=dish.veg_type,
                spice_level=dish.spice_level,
                price=dish.price,
                allowed=blocked is None,
                blocked_reason=blocked.message if blocked else None,
                quantity=mine.get(dish.id, 0),
            )
        )
    page.dishes.sort(key=lambda d: not d.allowed)
    return page


async def view_page(session: AsyncSession, group_id: str, key: str | None) -> GroupPage:
    group = await _group(session, group_id)
    return await _page(session, group, _member(group, key))


async def join(session: AsyncSession, group_id: str, data: JoinInput) -> JoinOut:
    group = await _open_group(session, group_id)
    if len(group.members) >= MAX_MEMBERS:
        raise TwiggyError(ErrorCode.GROUP_FULL, f"This group already has {MAX_MEMBERS} people")
    if any(m.name.casefold() == data.name.casefold() for m in group.members):
        raise TwiggyError(
            ErrorCode.NAME_TAKEN, f"Someone called {data.name} is already here. Add an initial."
        )
    key = secrets.token_urlsafe(24)
    known, other = split_allergens(data.allergens)
    session.add(
        GroupMember(
            group_id=group.id,
            key_hash=_hash(key),
            name=data.name,
            diet=data.diet,
            allergens=known,
            other_allergens=other,
        )
    )
    await session.flush()
    return JoinOut(member_key=key)


async def set_item(
    session: AsyncSession, group_id: str, key: str | None, dish_id: str, quantity: int
) -> GroupPage:
    """Set how many of a dish this friend wants; 0 removes it."""
    group = await _open_group(session, group_id)
    member = _member(group, key)
    if member is None:
        raise TwiggyError(ErrorCode.NOT_FOUND, "Join the group order first")
    line = next((i for i in member.items if i.dish_id == dish_id), None)
    if quantity == 0:
        if line:
            member.items.remove(line)
    else:
        dish = await session.get(Dish, dish_id)
        if dish is None or dish.restaurant_id != group.restaurant_id:
            raise TwiggyError(ErrorCode.NOT_FOUND, f"{group.restaurant.name} has no such dish")
        if blocked := _blocked(member, dish):
            raise blocked
        check_restaurant(group.host, group.restaurant)
        if quantity > MAX_QUANTITY_EACH:
            raise TwiggyError(ErrorCode.QUANTITY_LIMIT, f"At most {MAX_QUANTITY_EACH} of one dish")
        if line:
            line.quantity = quantity
        elif len(member.items) >= MAX_DISHES_EACH:
            raise TwiggyError(
                ErrorCode.QUANTITY_LIMIT, f"At most {MAX_DISHES_EACH} different dishes each"
            )
        else:
            member.items.append(GroupItem(dish_id=dish_id, dish=dish, quantity=quantity))
    await session.flush()
    return await _page(session, group, member)
