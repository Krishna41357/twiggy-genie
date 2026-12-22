import json
from datetime import timedelta

from sqlalchemy import select, update

from app.db import session_scope
from app.enums import ErrorCode
from app.models import Dish, Order, Restaurant


class Shopper:
    """A signed-in MCP client that returns structured results and checks refusal codes."""

    def __init__(self, client, token):
        self.client = client
        self.token = token
        self.headers = {"Authorization": f"Bearer {token}"}

    async def call(self, tool, **arguments):
        result = await self.client.call_tool(tool, arguments)
        assert not result.is_error, result.content[0].text
        return result.structured_content

    async def refused(self, code: ErrorCode, tool, **arguments):
        result = await self.client.call_tool(tool, arguments)
        assert result.is_error, f"{tool} should have been refused: {result.structured_content}"
        error = json.loads(result.content[0].text)["error"]
        assert error["code"] == code, error
        return error


async def find_dish(*conditions, city="Bengaluru", is_open=True) -> Dish:
    async with session_scope() as session:
        query = (
            select(Dish)
            .join(Dish.restaurant)
            .where(Restaurant.city == city, Restaurant.is_open == is_open, *conditions)
            .order_by(Dish.id)
            .limit(1)
        )
        return (await session.scalars(query)).one()


async def age_order(order_id: str, seconds: float) -> None:
    """Pretend the order was placed this many seconds earlier."""
    async with session_scope() as session:
        await session.execute(
            update(Order)
            .where(Order.id == order_id)
            .values(placed_at=Order.placed_at - timedelta(seconds=seconds))
        )
