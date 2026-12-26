"""The cart. Every write runs the guardrails before it touches a row."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from app.enums import ErrorCode, GroupStatus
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
            selectinload(Cart.group),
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
    if not cart.lines or cart.restaurant is None:
        raise TwiggyError(ErrorCode.CART_EMPTY, "The cart is empty")
    for line in cart.lines:
        if line.member is None:
            check_dish(user, line.dish)
        elif dish_violations(line.member, line.dish):  # each friend eats their own dishes
            raise TwiggyError(
                ErrorCode.ALLERGEN_CONFLICT,
                f"{line.dish.name} isn't suited to the friend who added it. Remove it first.",
                dish_id=line.dish.id,
            )
    check_restaurant(user, cart.restaurant)


def cart_total(cart: Cart) -> int:
    return sum(line.dish.price * line.quantity for line in cart.lines)


def cart_out(user: User, cart: Cart) -> CartOut:
    total = cart_total(cart)
    lines = cart.lines
    eta = None
    if lines:
        slowest = max(line.dish.prep_minutes for line in lines)
        eta = dish_eta(user.profile, cart.restaurant, slowest)
    # An open group fixes the restaurant even before anyone adds a dish.
    restaurant = cart.restaurant if lines or (cart.group and cart.group.is_open) else None
    return CartOut(
        restaurant_id=restaurant.id if restaurant else None,
        restaurant_name=restaurant.name if restaurant else None,
        items=[
            CartLine(
                dish_id=line.dish.id,
                name=line.dish.name,
                quantity=line.quantity,
                unit_price=line.dish.price,
                line_total=line.dish.price * line.quantity,
                added_by=line.added_by,
            )
            for line in lines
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
    open_group = cart.group is not None and cart.group.is_open
    if (cart.lines or open_group) and cart.restaurant_id != dish.restaurant_id:
        if not replace_cart:
            holds = "has food" if cart.lines else "is shared with friends for a group order"
            raise TwiggyError(
                ErrorCode.DIFFERENT_RESTAURANT,
                f"The cart {holds} from {cart.restaurant.name}. An order comes from one "
                "restaurant. Ask the user, then send replace_cart=true to start a new cart.",
            )
        cart.items.clear()
    if cart.group and cart.restaurant_id != dish.restaurant_id:
        cart.group.status = GroupStatus.CANCELLED  # it was for the old restaurant
        cart.group = None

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
        if any(entry.dish.id == dish_id.strip().upper() for entry in cart.lines):
            raise TwiggyError(
                ErrorCode.NOT_FOUND,
                "A friend added that dish. They can change it, or the user can remove it on the bill.",
            )
        raise TwiggyError(ErrorCode.NOT_FOUND, f"{dish_id} is not in the cart")
    if quantity == 0:
        cart.items.remove(line)
        if not cart.items and not cart.group:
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
