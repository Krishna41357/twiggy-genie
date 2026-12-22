"""The cart. Every write runs the guardrails before it touches a row."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from app.enums import ErrorCode
from app.errors import TwiggyError
from app.guardrails.rules import dish_violations
from app.models import Cart, CartItem, Dish, Restaurant, User
from app.schemas import CartLine, CartOut
from app.services.catalog import dish_eta, is_accepting

MAX_PER_DISH = 50


async def load_cart(session: AsyncSession, user: User, *, lock: bool = False) -> Cart:
    """The user's cart with fresh prices. `lock` makes concurrent writers wait their turn."""
    query = (
        select(Cart)
        .where(Cart.user_id == user.id)
        .options(
            selectinload(Cart.restaurant),
            selectinload(Cart.items).joinedload(CartItem.dish),
        )
        .execution_options(populate_existing=True)
    )
    if lock:
        query = query.with_for_update(of=Cart)
    return (await session.scalars(query)).one()


def check_restaurant(user: User, restaurant: Restaurant) -> None:
    if restaurant.city != user.profile.city:
        raise TwiggyError(
            ErrorCode.OUT_OF_DELIVERY_AREA,
            f"{restaurant.name} is in {restaurant.city}; you are in {user.profile.city}",
        )
    if not is_accepting(restaurant):
        raise TwiggyError(
            ErrorCode.RESTAURANT_CLOSED, f"{restaurant.name} is closed and can't take orders"
        )


def check_dish(user: User, dish: Dish) -> None:
    """Refuse a dish that breaks the user's allergies or diet. There is no override."""
    violations = dish_violations(user.profile, dish)
    if violations:
        raise TwiggyError(
            violations[0].code,
            "; ".join(v.reason for v in violations) + ". This can't be overridden.",
            dish_id=dish.id,
            violations=[v.code for v in violations],
        )


def check_cart(user: User, cart: Cart) -> None:
    """Re-check everything. The profile, the menu or the opening state may have changed."""
    if not cart.items or cart.restaurant is None:
        raise TwiggyError(ErrorCode.CART_EMPTY, "The cart is empty")
    for item in cart.items:
        check_dish(user, item.dish)
    check_restaurant(user, cart.restaurant)


def cart_total(cart: Cart) -> int:
    return sum(item.dish.price * item.quantity for item in cart.items)


def cart_out(user: User, cart: Cart) -> CartOut:
    total = cart_total(cart)
    eta = None
    if cart.items:
        slowest = max(item.dish.prep_minutes for item in cart.items)
        eta = dish_eta(user.profile, cart.restaurant, slowest)
    return CartOut(
        restaurant_id=cart.restaurant.id if cart.items else None,
        restaurant_name=cart.restaurant.name if cart.items else None,
        items=[
            CartLine(
                dish_id=item.dish_id,
                name=item.dish.name,
                quantity=item.quantity,
                unit_price=item.dish.price,
                line_total=item.dish.price * item.quantity,
            )
            for item in cart.items
        ],
        total=total,
        eta_minutes=eta,
        budget=user.profile.default_budget,
        over_budget=total > user.profile.default_budget,
    )


async def view_cart(session: AsyncSession, user: User) -> CartOut:
    return cart_out(user, await load_cart(session, user))


async def add_to_cart(
    session: AsyncSession, user: User, dish_id: str, quantity: int, *, replace_cart: bool = False
) -> CartOut:
    dish = await session.get(Dish, dish_id.strip().upper(), options=[joinedload(Dish.restaurant)])
    if dish is None:
        raise TwiggyError(ErrorCode.NOT_FOUND, f"There is no dish {dish_id}")
    check_dish(user, dish)
    check_restaurant(user, dish.restaurant)

    cart = await load_cart(session, user, lock=True)
    if cart.items and cart.restaurant_id != dish.restaurant_id:
        if not replace_cart:
            raise TwiggyError(
                ErrorCode.DIFFERENT_RESTAURANT,
                f"The cart has food from {cart.restaurant.name}. An order comes from one "
                "restaurant. Ask the user, then send replace_cart=true to start a new cart.",
            )
        cart.items.clear()

    line = next((item for item in cart.items if item.dish_id == dish.id), None)
    new_quantity = quantity + (line.quantity if line else 0)
    _check_quantity(new_quantity)
    if line:
        line.quantity = new_quantity
    else:
        cart.items.append(CartItem(dish_id=dish.id, quantity=quantity))
    cart.restaurant_id = dish.restaurant_id
    await session.flush()
    return cart_out(user, await load_cart(session, user))


async def update_cart_item(
    session: AsyncSession, user: User, dish_id: str, quantity: int
) -> CartOut:
    """Set the exact quantity of a dish already in the cart; 0 removes it."""
    cart = await load_cart(session, user, lock=True)
    line = next((i for i in cart.items if i.dish_id == dish_id.strip().upper()), None)
    if line is None:
        raise TwiggyError(ErrorCode.NOT_FOUND, f"{dish_id} is not in the cart")
    if quantity == 0:
        cart.items.remove(line)
        if not cart.items:
            cart.restaurant_id = None
    else:
        _check_quantity(quantity)
        check_dish(user, line.dish)
        line.quantity = quantity
    await session.flush()
    return cart_out(user, await load_cart(session, user))


def _check_quantity(quantity: int) -> None:
    if quantity > MAX_PER_DISH:
        raise TwiggyError(ErrorCode.QUANTITY_LIMIT, f"At most {MAX_PER_DISH} of one dish")
