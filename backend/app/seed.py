"""Load the Twiggy dataset. Safe to run again: rows are upserted by id.

python -m app.seed
"""

import asyncio
import json
from pathlib import Path

from pydantic import BaseModel, Field, TypeAdapter
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import engine, session_scope
from app.enums import Allergen, City, Cuisine, VegType
from app.guardrails.injection import sanitise
from app.models import Base, Dish, Restaurant

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


class RestaurantRow(BaseModel):
    id: str = Field(pattern=r"^R\d{3}$")
    name: str
    city: City
    cuisine: Cuisine
    description: str
    lat: float
    lng: float
    rating: float = Field(ge=0, le=5)
    open_hours: str = Field(pattern=r"^\d\d:\d\d-\d\d:\d\d$")
    is_open: bool
    price_band: int = Field(ge=1, le=4)


class DishRow(BaseModel):
    id: str = Field(pattern=r"^D\d{4}$")
    restaurant_id: str
    name: str
    veg_type: VegType
    jain_friendly: bool
    spice_level: int = Field(ge=0, le=5)  # the README says 1 to 5, but the data has zeros
    allergens: list[Allergen]
    price: int = Field(gt=0)
    prep_minutes: int = Field(gt=0)
    rating: float = Field(ge=0, le=5)


def _load(name: str, row: type[BaseModel]) -> list:
    return TypeAdapter(list[row]).validate_python(json.loads((DATA_DIR / name).read_text("utf-8")))


async def _upsert(session: AsyncSession, model: type[Base], rows: list[dict]) -> None:
    for start in range(0, len(rows), 500):
        statement = insert(model).values(rows[start : start + 500])
        updates = {c.name: statement.excluded[c.name] for c in model.__table__.c if c.name != "id"}
        await session.execute(statement.on_conflict_do_update(index_elements=["id"], set_=updates))


async def seed(session: AsyncSession) -> dict[str, int]:
    restaurants = []
    for row in _load("restaurants.json", RestaurantRow):
        values = row.model_dump(exclude={"description"})
        safe, flags = sanitise(row.description)
        restaurants.append(
            values
            | {
                "raw_description": row.description,
                "safe_description": safe,
                "injection_flags": flags,
            }
        )
    dishes = [row.model_dump() for row in _load("dishes.json", DishRow)]
    await _upsert(session, Restaurant, restaurants)
    await _upsert(session, Dish, dishes)
    return {
        "restaurants": len(restaurants),
        "dishes": len(dishes),
        "descriptions_filtered": sum(bool(r["injection_flags"]) for r in restaurants),
    }


async def main() -> None:
    async with session_scope() as session:
        counts = await seed(session)
    await engine.dispose()
    print(", ".join(f"{name}: {count}" for name, count in counts.items()))


if __name__ == "__main__":
    asyncio.run(main())
