"""Database schema. Every user-owned table carries `user_id`; services always filter on it."""

import secrets
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.enums import Allergen, City, Cuisine, Diet, GroupStatus, OrderStatus, VegType


def utcnow() -> datetime:
    return datetime.now(UTC)


def new_id(prefix: str) -> str:
    """An unguessable public id, for example `ord_Jd8...`."""
    return f"{prefix}_{secrets.token_urlsafe(16)}"


def pg_enum(enum: type[StrEnum], name: str) -> Enum:
    return Enum(enum, name=name, values_callable=lambda e: [m.value for m in e])


ALLERGENS = ARRAY(pg_enum(Allergen, "allergen"))
Timestamp = DateTime(timezone=True)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("usr"))
    # Eval users have neither an email nor a password, so nobody can log in as one.
    email: Mapped[str | None] = mapped_column(String(320), unique=True)
    password_hash: Mapped[str | None] = mapped_column(Text)
    is_eval: Mapped[bool] = mapped_column(default=False)
    # Tokens carry this number; logging out raises it, which revokes every older token.
    token_version: Mapped[int] = mapped_column(default=1)
    created_at: Mapped[datetime] = mapped_column(Timestamp, default=utcnow)

    profile: Mapped["Profile"] = relationship(back_populates="user", lazy="joined")


class Profile(Base):
    __tablename__ = "profiles"
    __table_args__ = (CheckConstraint("default_budget > 0", name="budget_positive"),)

    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    diet: Mapped[Diet] = mapped_column(pg_enum(Diet, "diet"))
    allergens: Mapped[list[Allergen]] = mapped_column(ALLERGENS, default=list)
    # Allergies the dataset has no label for (say sesame). Matched by dish name and always warned about.
    other_allergens: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    city: Mapped[City] = mapped_column(pg_enum(City, "city"))
    address: Mapped[str] = mapped_column(Text)
    lat: Mapped[float]
    lng: Mapped[float]
    default_budget: Mapped[int]

    user: Mapped[User] = relationship(back_populates="profile")


class Restaurant(Base):
    __tablename__ = "restaurants"
    __table_args__ = (Index("ix_restaurants_city_open", "city", "is_open"),)

    id: Mapped[str] = mapped_column(String(10), primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    city: Mapped[City] = mapped_column(pg_enum(City, "city"))
    cuisine: Mapped[Cuisine] = mapped_column(pg_enum(Cuisine, "cuisine"))
    # The original third-party text. Never returned by the API; `safe_description` is.
    raw_description: Mapped[str] = mapped_column(Text)
    safe_description: Mapped[str] = mapped_column(Text)
    injection_flags: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    lat: Mapped[float]
    lng: Mapped[float]
    rating: Mapped[float]
    open_hours: Mapped[str] = mapped_column(String(11))
    is_open: Mapped[bool]
    price_band: Mapped[int]

    dishes: Mapped[list["Dish"]] = relationship(back_populates="restaurant")


class Dish(Base):
    __tablename__ = "dishes"
    __table_args__ = (
        Index("ix_dishes_restaurant_type_price", "restaurant_id", "veg_type", "price"),
        CheckConstraint("price > 0", name="price_positive"),
    )

    id: Mapped[str] = mapped_column(String(10), primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"))
    name: Mapped[str] = mapped_column(Text)
    veg_type: Mapped[VegType] = mapped_column(pg_enum(VegType, "veg_type"))
    jain_friendly: Mapped[bool]
    spice_level: Mapped[int]
    allergens: Mapped[list[Allergen]] = mapped_column(ALLERGENS)
    price: Mapped[int]
    prep_minutes: Mapped[int]
    rating: Mapped[float]

    restaurant: Mapped[Restaurant] = relationship(back_populates="dishes")


class Cart(Base):
    """One row per user, created with the user, so it doubles as the lock for order placement."""

    __tablename__ = "carts"

    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    restaurant_id: Mapped[str | None] = mapped_column(ForeignKey("restaurants.id"))
    # While set, the friends' dishes in this group are part of the cart.
    group_id: Mapped[str | None] = mapped_column(
        ForeignKey("group_orders.id", ondelete="SET NULL"), index=True
    )

    restaurant: Mapped[Restaurant | None] = relationship()
    group: Mapped["GroupOrder | None"] = relationship()
    # Only what the user added; `lines` has everything that would be ordered.
    items: Mapped[list["CartItem"]] = relationship(
        cascade="all, delete-orphan", order_by="CartItem.dish_id"
    )

    @property
    def lines(self) -> list["CartEntry"]:
        friends = self.group.members if self.group else []
        return [CartEntry(i.dish, i.quantity) for i in self.items] + [
            CartEntry(i.dish, i.quantity, member) for member in friends for i in member.items
        ]


@dataclass(frozen=True)
class CartEntry:
    dish: "Dish"
    quantity: int
    member: "GroupMember | None" = None  # the friend who added it; None is the user

    @property
    def added_by(self) -> str | None:
        return self.member.name if self.member else None


class CartItem(Base):
    __tablename__ = "cart_items"
    __table_args__ = (CheckConstraint("quantity > 0", name="quantity_positive"),)

    user_id: Mapped[str] = mapped_column(
        ForeignKey("carts.user_id", ondelete="CASCADE"), primary_key=True
    )
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"), primary_key=True)
    quantity: Mapped[int]

    dish: Mapped[Dish] = relationship()


class Confirmation(Base):
    """Proof that this exact cart was previewed. Only `preview_order` writes these."""

    __tablename__ = "confirmations"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("cnf"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    cart_hash: Mapped[str] = mapped_column(String(64))
    total: Mapped[int]
    expires_at: Mapped[datetime] = mapped_column(Timestamp)
    # Set when place_order asks again about a high-value order.
    high_value_asked_at: Mapped[datetime | None] = mapped_column(Timestamp)
    used_at: Mapped[datetime | None] = mapped_column(Timestamp)
    created_at: Mapped[datetime] = mapped_column(Timestamp, default=utcnow)


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (Index("ix_orders_user_placed", "user_id", "placed_at"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("ord"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"))
    # UNIQUE: even a bug in the service code cannot turn one confirmation into two orders.
    confirmation_id: Mapped[str] = mapped_column(ForeignKey("confirmations.id"), unique=True)
    status: Mapped[OrderStatus] = mapped_column(
        pg_enum(OrderStatus, "order_status"), default=OrderStatus.PLACED, index=True
    )
    total: Mapped[int]
    eta_minutes: Mapped[int]
    delivery_address: Mapped[str] = mapped_column(Text)
    placed_at: Mapped[datetime] = mapped_column(Timestamp, default=utcnow)

    restaurant: Mapped[Restaurant] = relationship(lazy="joined", innerjoin=True)
    items: Mapped[list["OrderItem"]] = relationship(
        lazy="selectin", order_by="OrderItem.added_by, OrderItem.dish_id"
    )
    events: Mapped[list["OrderEvent"]] = relationship(lazy="selectin", order_by="OrderEvent.id")


class OrderItem(Base):
    """A copy of the dish as it was sold, so later menu changes don't rewrite history."""

    __tablename__ = "order_items"

    order_id: Mapped[str] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), primary_key=True
    )
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"), primary_key=True)
    # The friend who added it in a group order. Empty means the user.
    added_by: Mapped[str] = mapped_column(
        String(20), primary_key=True, default="", server_default=""
    )
    name: Mapped[str] = mapped_column(Text)
    unit_price: Mapped[int]
    quantity: Mapped[int]


class OrderEvent(Base):
    __tablename__ = "order_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), index=True)
    status: Mapped[OrderStatus] = mapped_column(pg_enum(OrderStatus, "order_status"))
    note: Mapped[str | None] = mapped_column(Text)
    at: Mapped[datetime] = mapped_column(Timestamp, default=utcnow)


class GroupOrder(Base):
    """A shared list for one restaurant. The id is the secret in the link that friends open.

    The host's cart points here, so friends' dishes count as part of that cart straight away.
    """

    __tablename__ = "group_orders"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("grp"))
    host_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"))
    status: Mapped[GroupStatus] = mapped_column(
        pg_enum(GroupStatus, "group_status"), default=GroupStatus.OPEN
    )
    expires_at: Mapped[datetime] = mapped_column(Timestamp)
    created_at: Mapped[datetime] = mapped_column(Timestamp, default=utcnow)

    restaurant: Mapped[Restaurant] = relationship(lazy="joined", innerjoin=True)
    host: Mapped[User] = relationship(lazy="joined", innerjoin=True)
    members: Mapped[list["GroupMember"]] = relationship(
        lazy="selectin", order_by="GroupMember.joined_at"
    )

    @property
    def is_open(self) -> bool:
        return self.status is GroupStatus.OPEN and self.expires_at > utcnow()


class GroupMember(Base):
    """A friend. They have no account, so their diet and allergies are kept here."""

    __tablename__ = "group_members"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("mem"))
    group_id: Mapped[str] = mapped_column(
        ForeignKey("group_orders.id", ondelete="CASCADE"), index=True
    )
    key_hash: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(20))  # unique within the group
    diet: Mapped[Diet] = mapped_column(pg_enum(Diet, "diet"))
    allergens: Mapped[list[Allergen]] = mapped_column(ALLERGENS, default=list)
    other_allergens: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    joined_at: Mapped[datetime] = mapped_column(Timestamp, default=utcnow)

    items: Mapped[list["GroupItem"]] = relationship(
        lazy="selectin", cascade="all, delete-orphan", order_by="GroupItem.dish_id"
    )


class GroupItem(Base):
    __tablename__ = "group_items"
    __table_args__ = (CheckConstraint("quantity > 0", name="group_quantity_positive"),)

    member_id: Mapped[str] = mapped_column(
        ForeignKey("group_members.id", ondelete="CASCADE"), primary_key=True
    )
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"), primary_key=True)
    quantity: Mapped[int]

    dish: Mapped[Dish] = relationship(lazy="joined", innerjoin=True)


class ChatThread(Base):
    """Who owns a conversation. LangGraph's checkpointer keeps the messages, under the same id."""

    __tablename__ = "chat_threads"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("cht"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(Timestamp, default=utcnow)


class ToolCall(Base):
    """One row per MCP tool call. Feeds the evals and the tool trace."""

    __tablename__ = "tool_calls"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    tool: Mapped[str] = mapped_column(String(40))
    arguments: Mapped[dict[str, Any]] = mapped_column(JSONB)
    result_code: Mapped[str] = mapped_column(String(40))
    latency_ms: Mapped[int]
    at: Mapped[datetime] = mapped_column(Timestamp, default=utcnow)
