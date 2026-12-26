"""REST routes for restaurants, cart and orders. Thin wrappers over the same services as MCP."""

from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from app.api.deps import CurrentUser, Session
from app.enums import Allergen, Cuisine, SortBy
from app.models import utcnow
from app.schemas import CartOut, Menu, OrderOut, Preview, SearchResult, SuggestionsOut, UsualOut
from app.services import cart, catalog, orders, suggestions, usuals
from app.services.weather import current_weather

router = APIRouter(prefix="/api", tags=["commerce"])


class AddItem(BaseModel):
    dish_id: str
    quantity: int = Field(1, ge=1)
    replace_cart: bool = False


class SetQuantity(BaseModel):
    quantity: int = Field(ge=0)


class PlaceOrder(BaseModel):
    confirmation_id: str
    confirm_high_value: bool = False


class CancelOrder(BaseModel):
    reason: str | None = Field(None, max_length=200)


@router.get("/restaurants")
async def search(
    user: CurrentUser,
    session: Session,
    query: str | None = None,
    cuisine: Cuisine | None = None,
    veg_only: bool = False,
    max_price: Annotated[int | None, Query(gt=0, le=1_000_000)] = None,
    min_rating: Annotated[float | None, Query(ge=0, le=5)] = None,
    max_eta_minutes: Annotated[int | None, Query(gt=0, le=10_000)] = None,
    min_spice: Annotated[int | None, Query(ge=0, le=5)] = None,
    max_spice: Annotated[int | None, Query(ge=0, le=5)] = None,
    exclude_allergens: Annotated[list[Allergen], Query()] = [],
    open_only: bool = False,
    sort_by: SortBy = SortBy.RELEVANCE,
    limit: Annotated[int, Query(ge=1, le=20)] = 10,
) -> SearchResult:
    filters = catalog.SearchFilters(
        query=query,
        cuisine=cuisine,
        veg_only=veg_only,
        max_price=max_price,
        min_rating=min_rating,
        max_eta_minutes=max_eta_minutes,
        min_spice=min_spice,
        max_spice=max_spice,
        exclude_allergens=tuple(exclude_allergens),
        open_only=open_only,
        sort_by=sort_by,
        limit=limit,
    )
    return await catalog.search_restaurants(session, user, filters)


@router.get("/restaurants/{restaurant_id}/menu")
async def menu(restaurant_id: str, user: CurrentUser, session: Session) -> Menu:
    return await catalog.get_menu(session, user, restaurant_id)


@router.get("/cart")
async def view_cart(user: CurrentUser, session: Session) -> CartOut:
    return await cart.view_cart(session, user)


@router.post("/cart/items")
async def add_item(body: AddItem, user: CurrentUser, session: Session) -> CartOut:
    return await cart.add_to_cart(
        session, user, body.dish_id, body.quantity, replace_cart=body.replace_cart
    )


@router.put("/cart/items/{dish_id}")
async def set_quantity(
    dish_id: str, body: SetQuantity, user: CurrentUser, session: Session
) -> CartOut:
    return await cart.update_cart_item(session, user, dish_id, body.quantity)


@router.post("/orders/preview")
async def preview(user: CurrentUser, session: Session) -> Preview:
    return await orders.preview_order(session, user)


@router.post("/orders", status_code=201)
async def place(body: PlaceOrder, user: CurrentUser, session: Session) -> OrderOut:
    return await orders.place_order(
        session, user, body.confirmation_id, confirm_high_value=body.confirm_high_value
    )


@router.get("/orders")
async def order_history(user: CurrentUser, session: Session) -> list[OrderOut]:
    return await orders.list_orders(session, user)


@router.get("/usuals")
async def usual_orders(user: CurrentUser, session: Session) -> list[UsualOut]:
    return await usuals.list_usuals(session, user)


@router.get("/suggestions")
async def suggested_dishes(user: CurrentUser, session: Session) -> SuggestionsOut:
    weather = await current_weather(user.profile.city)
    return await suggestions.suggest(session, user, utcnow(), weather)


@router.get("/orders/{order_id}")
async def track(order_id: str, user: CurrentUser, session: Session) -> OrderOut:
    return await orders.track_order(session, user, order_id)


@router.post("/orders/{order_id}/cancel")
async def cancel(order_id: str, body: CancelOrder, user: CurrentUser, session: Session) -> OrderOut:
    return await orders.cancel_order(session, user, order_id, body.reason)
