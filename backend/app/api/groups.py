"""Group orders. The host signs in as usual; friends need only the link and their own key."""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, Path
from pydantic import BaseModel, Field

from app.api.deps import CurrentUser, Session, limit_group_joins
from app.schemas import CartOut, GroupOut, GroupPage, JoinInput, JoinOut
from app.services import groups

router = APIRouter(prefix="/api", tags=["group orders"])

MemberKey = Annotated[str | None, Header(alias="X-Group-Key", max_length=100)]
GroupId = Annotated[str, Path(pattern=r"^[\w-]{1,40}$")]
DishId = Annotated[str, Path(pattern=r"^\w{1,10}$")]


class GroupQuantity(BaseModel):
    quantity: int = Field(ge=0)


class StartGroup(BaseModel):
    restaurant_id: str | None = Field(
        None, pattern=r"^\w{1,10}$", description="Needed only when the cart is empty"
    )


@router.get("/group")
async def current(user: CurrentUser, session: Session) -> GroupOut | None:
    return await groups.current_group(session, user)


@router.post("/group")
async def start(user: CurrentUser, session: Session, body: StartGroup | None = None) -> GroupOut:
    return await groups.start_group(session, user, body.restaurant_id if body else None)


@router.post("/group/close")
async def close(user: CurrentUser, session: Session) -> GroupOut:
    return await groups.close_group(session, user)


@router.delete("/group")
async def cancel(user: CurrentUser, session: Session) -> CartOut:
    return await groups.cancel_group(session, user)


@router.delete("/group/items/{dish_id}")
async def remove_item(dish_id: DishId, name: str, user: CurrentUser, session: Session) -> CartOut:
    return await groups.remove_item(session, user, name, dish_id)


@router.get("/join/{group_id}")
async def page(group_id: GroupId, session: Session, key: MemberKey = None) -> GroupPage:
    return await groups.view_page(session, group_id, key)


@router.post("/join/{group_id}", status_code=201, dependencies=[Depends(limit_group_joins)])
async def join(group_id: GroupId, body: JoinInput, session: Session) -> JoinOut:
    return await groups.join(session, group_id, body)


@router.put("/join/{group_id}/items/{dish_id}")
async def set_item(
    group_id: GroupId, dish_id: DishId, body: GroupQuantity, session: Session, key: MemberKey = None
) -> GroupPage:
    return await groups.set_item(session, group_id, key, dish_id, body.quantity)
