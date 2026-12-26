"""Current weather in each delivery city, from Open-Meteo. Optional: without it, `None`.

One request covers all six city centres, so no user's address is ever sent.
"""

import asyncio
import logging
import time
from dataclasses import dataclass

import httpx2
from pydantic import BaseModel, TypeAdapter

from app.config import get_settings
from app.enums import City, DishLabel
from app.geo import CITY_CENTRES

logger = logging.getLogger(__name__)

KEEP_SECONDS = 30 * 60
RETRY_SECONDS = 5 * 60  # after a failure, so a broken service doesn't slow every new chat
HOT, COLD = 35, 18  # °C, "feels like"
RAIN_CODES = {*range(51, 68), 80, 81, 82, 95, 96, 99}  # WMO codes: drizzle, rain, showers, storms


@dataclass(frozen=True)
class Weather:
    feels_like: float
    raining: bool

    @property
    def label(self) -> DishLabel | None:
        if self.raining:
            return DishLabel.RAINY
        if self.feels_like >= HOT:
            return DishLabel.HOT
        if self.feels_like <= COLD:
            return DishLabel.COLD
        return None


class _Current(BaseModel):
    apparent_temperature: float
    precipitation: float
    weather_code: int


class _Place(BaseModel):
    current: _Current


_saved: dict[City, Weather] = {}
_fresh_until = 0.0
_lock = asyncio.Lock()


async def _fetch() -> dict[City, Weather]:
    params = {
        "latitude": ",".join(str(lat) for lat, _ in CITY_CENTRES.values()),
        "longitude": ",".join(str(lng) for _, lng in CITY_CENTRES.values()),
        "current": "apparent_temperature,precipitation,weather_code",
    }
    async with asyncio.timeout(get_settings().weather_timeout_seconds):
        async with httpx2.AsyncClient() as http:
            response = await http.get(get_settings().weather_url, params=params)
    response.raise_for_status()
    places = TypeAdapter(list[_Place]).validate_python(response.json())
    return {
        city: Weather(
            place.current.apparent_temperature,
            place.current.precipitation > 0 or place.current.weather_code in RAIN_CODES,
        )
        for city, place in zip(CITY_CENTRES, places, strict=True)
    }


async def current_weather(city: City) -> Weather | None:
    global _saved, _fresh_until
    if not get_settings().weather_url:
        return None
    async with _lock:  # several new chats at once share one request
        if time.monotonic() >= _fresh_until:
            try:
                _saved, keep = await _fetch(), KEEP_SECONDS
            except (httpx2.HTTPError, TimeoutError, ValueError) as error:
                logger.warning("No weather, so suggestions use the time only: %r", error)
                _saved, keep = {}, RETRY_SECONDS
            _fresh_until = time.monotonic() + keep
        return _saved.get(city)
