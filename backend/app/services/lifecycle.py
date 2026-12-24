"""Order state machine and simulator.

An order's status is a function of how long ago it was placed. `advance` applies whichever steps
are due, one at a time. It runs whenever someone reads an order and also from a background loop,
so a server that slept or restarted catches up with correct timestamps and loses nothing.
"""

import asyncio
import logging
import math
from datetime import datetime, timedelta

from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.enums import OrderStatus
from app.models import Order, OrderEvent, utcnow

logger = logging.getLogger(__name__)

ALLOWED_TRANSITIONS: dict[OrderStatus, set[OrderStatus]] = {
    OrderStatus.PLACED: {OrderStatus.ACCEPTED, OrderStatus.CANCELLED},
    OrderStatus.ACCEPTED: {OrderStatus.PREPARING, OrderStatus.CANCELLED},
    OrderStatus.PREPARING: {OrderStatus.OUT_FOR_DELIVERY},
    OrderStatus.OUT_FOR_DELIVERY: {OrderStatus.DELIVERED},
    OrderStatus.DELIVERED: set(),
    OrderStatus.CANCELLED: set(),
}
CANCELLABLE = {s for s, nexts in ALLOWED_TRANSITIONS.items() if OrderStatus.CANCELLED in nexts}
FINISHED = {s for s, nexts in ALLOWED_TRANSITIONS.items() if not nexts}


class IllegalTransition(Exception):
    pass


def schedule() -> list[tuple[OrderStatus, float]]:
    """(status, seconds after placing) in order."""
    s = get_settings()
    return [
        (OrderStatus.ACCEPTED, s.sim_accepted_after),
        (OrderStatus.PREPARING, s.sim_preparing_after),
        (OrderStatus.OUT_FOR_DELIVERY, s.sim_out_for_delivery_after),
        (OrderStatus.DELIVERED, s.sim_delivered_after),
    ]


def move_to(order: Order, status: OrderStatus, at: datetime, note: str | None = None) -> None:
    """The only function that changes an order's status."""
    if status not in ALLOWED_TRANSITIONS[order.status]:
        raise IllegalTransition(f"{order.status} -> {status}")
    order.status = status
    order.events.append(OrderEvent(status=status, at=at, note=note))


def advance(order: Order, now: datetime) -> bool:
    """Apply every step that is due. Returns True if the status changed."""
    changed = False
    for status, seconds in schedule():
        due = order.placed_at + timedelta(seconds=seconds)
        if due <= now and status in ALLOWED_TRANSITIONS[order.status]:
            move_to(order, status, due)
            changed = True
    return changed


def cancel_seconds_left(order: Order, now: datetime) -> int | None:
    """Sent as a duration, not a time, so a countdown is right even if the user's clock isn't."""
    if order.status not in CANCELLABLE:
        return None
    ends = order.placed_at + timedelta(seconds=get_settings().sim_preparing_after)
    return max(0, math.ceil((ends - now).total_seconds()))


async def tick() -> int:
    """Advance all live orders once. Skips rows another request holds."""
    async with session_scope() as session:
        orders = await session.scalars(
            select(Order)
            .where(Order.status.not_in(FINISHED))
            .with_for_update(of=Order, skip_locked=True)
        )
        now = utcnow()
        return sum(advance(order, now) for order in orders)


async def run_simulator() -> None:
    while True:
        try:
            await tick()
        except Exception:
            logger.exception("Simulator tick failed; trying again")
        await asyncio.sleep(get_settings().sim_tick_seconds)
