"""Group orders: friends add dishes from a shared link, and only the host can order.

A dish must be safe for the friend who picks it and for the host whose order it becomes. Closing
the group moves the dishes through the normal `add_to_cart`, so an order still needs the host's
preview and yes, with every guardrail.
"""

import hashlib
import secrets
from collections import Counter
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.enums import ErrorCode, GroupStatus
from app.errors import TwiggyError
from app.guardrails.rules import dish_violations
from app.models import Dish, GroupItem, GroupMember, GroupOrder, User, utcnow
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
from app.services.cart import add_to_cart, check_restaurant, load_cart

MAX_MEMBERS = 20
MAX_DISHES_EACH = 10
MAX_QUANTITY_EACH = 10


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def _is_open(group: GroupOrder) -> bool:
    return group.status is GroupStatus.OPEN and group.expires_at > utcnow()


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
    expired = group.status is GroupStatus.OPEN and not _is_open(group)
    return GroupOut(
        group_id=group.id,
        restaurant_name=group.restaurant.name,
        status=GroupStatus.CANCELLED if expired else group.status,
        expires_at=group.expires_at,
        people=people,
        total=sum(p.total for p in people),
    )


# ---------- The host ----------


async def _latest(session: AsyncSession, host: User, *, lock: bool = False) -> GroupOrder | None:
    """The host's newest group that hasn't expired or been cancelled."""
    query = (
        select(GroupOrder)
        .where(
            GroupOrder.host_id == host.id,
            GroupOrder.status != GroupStatus.CANCELLED,
            GroupOrder.expires_at > utcnow(),
        )
        .order_by(GroupOrder.created_at.desc())
        .limit(1)
        .execution_options(populate_existing=True)
    )
    if lock:
        query = query.with_for_update(of=GroupOrder)
    return await session.scalar(query)


async def current_group(session: AsyncSession, host: User) -> GroupOut | None:
    group = await _latest(session, host)
    return group_out(group) if group else None


async def start_group(session: AsyncSession, host: User) -> GroupOut:
    """Share the restaurant in the host's cart. Returns the open group if there is one."""
    cart = await load_cart(session, host, lock=True)  # so two clicks can't start two groups
    group = await _latest(session, host)
    if group and group.status is GroupStatus.OPEN:
        return group_out(group)
    if not cart.items:
        raise TwiggyError(ErrorCode.CART_EMPTY, "Add a dish first, so friends get that restaurant")
    check_restaurant(host, cart.restaurant)
    group = GroupOrder(
        host_id=host.id,
        restaurant_id=cart.restaurant_id,
        expires_at=utcnow() + timedelta(hours=get_settings().group_order_hours),
    )
    session.add(group)
    await session.flush()
    await session.refresh(group, ["restaurant", "members"])
    return group_out(group)


async def cancel_group(session: AsyncSession, host: User) -> None:
    """Stop the group, or clear a closed one off the bill. The cart is left alone."""
    if group := await _latest(session, host, lock=True):
        group.status = GroupStatus.CANCELLED


async def close_group(session: AsyncSession, host: User) -> CartOut:
    """Stop taking dishes and add them all to the host's cart, or none if any is refused."""
    group = await _latest(session, host, lock=True)
    if group is None or group.status is not GroupStatus.OPEN:
        raise TwiggyError(ErrorCode.GROUP_CLOSED, "You have no open group order")
    totals: Counter[str] = Counter()
    for member in group.members:
        for item in member.items:
            totals[item.dish_id] += item.quantity
    if not totals:
        raise TwiggyError(ErrorCode.CART_EMPTY, "Nobody has added a dish yet")
    cart = await load_cart(session, host, lock=True)
    if cart.items and cart.restaurant_id != group.restaurant_id:
        raise TwiggyError(
            ErrorCode.DIFFERENT_RESTAURANT,
            f"Your cart now has food from {cart.restaurant.name}, but this group order is for "
            f"{group.restaurant.name}. Empty the cart first, or stop the group order.",
        )
    group.status = GroupStatus.CLOSED
    for dish_id, quantity in sorted(totals.items()):
        filled = await add_to_cart(session, host, dish_id, quantity)
    return filled


async def dishes_waiting(session: AsyncSession, host: User) -> str | None:
    """For the preview's warning. Counts only: friends' names are text a model might read."""
    group = await _latest(session, host)
    if group is None or group.status is not GroupStatus.OPEN:
        return None
    count = sum(item.quantity for member in group.members for item in member.items)
    return f"{count} item{'s' if count > 1 else ''}" if count else None


# ---------- Friends ----------


async def _group(session: AsyncSession, group_id: str, *, lock: bool = False) -> GroupOrder:
    query = (
        select(GroupOrder)
        .where(GroupOrder.id == group_id)
        .execution_options(populate_existing=True)
    )
    if lock:
        query = query.with_for_update(of=GroupOrder)
    group = await session.scalar(query)
    if group is None:
        raise TwiggyError(ErrorCode.NOT_FOUND, "This group order link isn't valid")
    return group


async def _open_group(session: AsyncSession, group_id: str) -> GroupOrder:
    """Locked, so a dish can't slip in while the host is closing the group."""
    group = await _group(session, group_id, lock=True)
    if not _is_open(group):
        raise TwiggyError(ErrorCode.GROUP_CLOSED, "This group order is closed")
    return group


def _member(group: GroupOrder, key: str | None) -> GroupMember | None:
    hashed = _hash(key or "")
    return next((m for m in group.members if secrets.compare_digest(m.key_hash, hashed)), None)


def _blocked(group: GroupOrder, member: GroupMember, dish: Dish) -> TwiggyError | None:
    if own := dish_violations(member, dish):
        return TwiggyError(own[0].code, "; ".join(v.reason for v in own))
    if host := dish_violations(group.host.profile, dish):
        # Don't say why: the host's allergies are private.
        return TwiggyError(host[0].code, "The person placing this order can't order this dish")
    return None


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
    if not _is_open(group):
        return page
    mine = {i.dish_id: i.quantity for i in member.items}
    dishes = await session.scalars(
        select(Dish).where(Dish.restaurant_id == group.restaurant_id).order_by(Dish.id)
    )
    for dish in dishes:
        blocked = _blocked(group, member, dish)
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
        if blocked := _blocked(group, member, dish):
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
