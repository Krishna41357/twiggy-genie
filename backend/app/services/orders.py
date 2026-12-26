"""Preview, place, track and cancel.

The only way to create an order:

    preview_order  ->  confirmation row (user + cart hash + total + expiry)
    place_order    ->  checks that row against the live cart, uses it up, writes the order

A model can invent an id, skip the preview or say yes on the user's behalf. None of that produces
a matching row in the `confirmations` table.
"""

import hashlib
import json
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.enums import ErrorCode, GroupStatus, OrderStatus
from app.errors import TwiggyError
from app.guardrails.rules import dish_violations
from app.models import Cart, Confirmation, Order, OrderEvent, OrderItem, User, utcnow
from app.schemas import CartLine, OrderEventOut, OrderOut, Preview
from app.services.cart import cart_out, cart_total, check_cart, load_cart
from app.services.lifecycle import (
    CANCELLABLE,
    advance,
    cancel_seconds_left,
    expect_movement,
    move_to,
)


def cart_fingerprint(user: User, cart: Cart) -> str:
    """Changes if any dish, quantity, price, the restaurant or the address changes."""
    content = {
        "user": user.id,
        "restaurant": cart.restaurant_id,
        "address": [user.profile.address, user.profile.lat, user.profile.lng],
        "items": sorted(
            [i.dish.id, i.quantity, i.dish.price, i.added_by or ""] for i in cart.lines
        ),
    }
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()


async def preview_order(session: AsyncSession, user: User) -> Preview:
    settings = get_settings()
    cart = await load_cart(session, user, lock=True)
    check_cart(user, cart)
    total = cart_total(cart)
    confirmation = Confirmation(
        user_id=user.id,
        cart_hash=cart_fingerprint(user, cart),
        total=total,
        expires_at=utcnow() + timedelta(seconds=settings.confirmation_ttl_seconds),
    )
    session.add(confirmation)
    await session.flush()

    profile = user.profile
    high_value = total > settings.high_value_limit
    warnings = []
    if total > profile.default_budget:
        warnings.append(f"₹{total:,} is over the usual budget of ₹{profile.default_budget:,}.")
    if high_value:
        warnings.append(
            f"₹{total:,} is above ₹{settings.high_value_limit:,}, so it needs a second yes."
        )
    if profile.other_allergens:
        warnings.append(
            f"The menu data has no labels for {', '.join(profile.other_allergens)}, so Twiggy "
            "can't promise these dishes are free of it."
        )
    for line in cart.lines:  # a friend's dish is the friend's choice, but the user should know
        if line.member and (reasons := dish_violations(profile, line.dish)):
            warnings.append(
                f"A friend's dish isn't suited to you: {'; '.join(v.reason for v in reasons)}."
            )
    return Preview(
        confirmation_id=confirmation.id,
        expires_at=confirmation.expires_at,
        cart=cart_out(user, cart),
        delivery_address=profile.address,
        requires_high_value_confirmation=high_value,
        warnings=warnings,
    )


async def place_order(
    session: AsyncSession, user: User, confirmation_id: str, *, confirm_high_value: bool = False
) -> OrderOut:
    settings = get_settings()
    # The cart row is the per-user lock: two simultaneous calls run one after the other.
    cart = await load_cart(session, user, lock=True)
    confirmation = await session.scalar(
        select(Confirmation)
        .where(Confirmation.id == confirmation_id, Confirmation.user_id == user.id)
        .with_for_update()
    )
    if confirmation is None:
        raise TwiggyError(
            ErrorCode.CONFIRMATION_INVALID,
            "That confirmation id was not issued to this user. Call preview_order first.",
        )
    if confirmation.used_at:
        order_id = await session.scalar(
            select(Order.id).where(Order.confirmation_id == confirmation.id)
        )
        raise TwiggyError(
            ErrorCode.CONFIRMATION_USED,
            "That confirmation was already used, so no second order was placed.",
            order_id=order_id,
        )
    if confirmation.expires_at <= utcnow():
        raise TwiggyError(
            ErrorCode.CONFIRMATION_EXPIRED,
            "That confirmation expired. Call preview_order again and show the user.",
        )
    check_cart(user, cart)
    if confirmation.cart_hash != cart_fingerprint(user, cart):
        raise TwiggyError(
            ErrorCode.CART_CHANGED,
            "The cart, a price or the address changed after the preview. Preview it again.",
        )
    if confirmation.total > settings.high_value_limit and not (
        confirm_high_value and confirmation.high_value_asked_at
    ):
        # The first attempt always lands here, even if the caller sends the flag straight away.
        confirmation.high_value_asked_at = confirmation.high_value_asked_at or utcnow()
        await session.commit()
        raise TwiggyError(
            ErrorCode.HIGH_VALUE_CONFIRMATION_REQUIRED,
            f"Not placed. This order is ₹{confirmation.total}, above "
            f"₹{settings.high_value_limit}. Ask the user again, stating the total. Only if they "
            "say yes, call place_order with the same id and confirm_high_value=true.",
            total=confirmation.total,
            limit=settings.high_value_limit,
        )

    now = utcnow()
    confirmation.used_at = now
    snapshot = cart_out(user, cart)
    order = Order(
        user_id=user.id,
        restaurant_id=cart.restaurant_id,
        confirmation_id=confirmation.id,
        status=OrderStatus.PLACED,
        total=snapshot.total,
        eta_minutes=snapshot.eta_minutes,
        delivery_address=user.profile.address,
        placed_at=now,
        items=[
            OrderItem(
                dish_id=line.dish_id,
                name=line.name,
                unit_price=line.unit_price,
                quantity=line.quantity,
                added_by=line.added_by or "",
            )
            for line in snapshot.items
        ],
        events=[OrderEvent(status=OrderStatus.PLACED, at=now)],
    )
    session.add(order)
    cart.items.clear()
    cart.restaurant_id = None
    if cart.group:
        cart.group.status = GroupStatus.CLOSED
        cart.group = None
    await session.flush()
    expect_movement()
    await session.refresh(order, ["restaurant"])
    return order_out(order)


async def _own_order(session: AsyncSession, user: User, order_id: str) -> Order:
    """Somebody else's order gives the same answer as one that doesn't exist."""
    order = await session.scalar(
        select(Order)
        .where(Order.id == order_id, Order.user_id == user.id)
        .with_for_update(of=Order)
    )
    if order is None:
        raise TwiggyError(ErrorCode.NOT_FOUND, f"You have no order {order_id}")
    advance(order, utcnow())
    return order


async def track_order(session: AsyncSession, user: User, order_id: str) -> OrderOut:
    order = await _own_order(session, user, order_id)
    await session.flush()
    return order_out(order)


async def list_orders(session: AsyncSession, user: User, limit: int = 20) -> list[OrderOut]:
    orders = await session.scalars(
        select(Order).where(Order.user_id == user.id).order_by(Order.placed_at.desc()).limit(limit)
    )
    return [order_out(order) for order in orders]


async def cancel_order(
    session: AsyncSession, user: User, order_id: str, reason: str | None = None
) -> OrderOut:
    order = await _own_order(session, user, order_id)
    if order.status not in CANCELLABLE:
        await session.commit()  # keep the status the clock just reached
        raise TwiggyError(
            ErrorCode.CANNOT_CANCEL,
            f"The order is {order.status}. It can only be cancelled before the kitchen starts.",
            status=order.status,
        )
    move_to(order, OrderStatus.CANCELLED, utcnow(), note=reason)
    await session.flush()
    return order_out(order)


def order_out(order: Order) -> OrderOut:
    return OrderOut(
        order_id=order.id,
        status=order.status,
        restaurant_id=order.restaurant_id,
        restaurant_name=order.restaurant.name,
        items=[
            CartLine(
                dish_id=i.dish_id,
                name=i.name,
                quantity=i.quantity,
                unit_price=i.unit_price,
                line_total=i.unit_price * i.quantity,
                added_by=i.added_by or None,
            )
            for i in order.items
        ],
        total=order.total,
        eta_minutes=order.eta_minutes,
        delivery_address=order.delivery_address,
        placed_at=order.placed_at,
        timeline=[OrderEventOut(status=e.status, at=e.at, note=e.note) for e in order.events],
        can_cancel=order.status in CANCELLABLE,
        cancel_seconds_left=cancel_seconds_left(order, utcnow()),
    )
