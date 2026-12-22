"""City centres, distance and delivery time."""

from math import asin, ceil, cos, radians, sin, sqrt

from app.config import get_settings
from app.enums import City

# Used when a user gives a city but no coordinates (every eval user does this).
CITY_CENTRES: dict[City, tuple[float, float]] = {
    City.BENGALURU: (12.9716, 77.5946),
    City.CHENNAI: (13.0827, 80.2707),
    City.DELHI: (28.6139, 77.2090),
    City.HYDERABAD: (17.3850, 78.4867),
    City.MUMBAI: (19.0760, 72.8777),
    City.PUNE: (18.5204, 73.8567),
}

CITY_ALIASES = {
    "bangalore": City.BENGALURU,
    "madras": City.CHENNAI,
    "new delhi": City.DELHI,
    "bombay": City.MUMBAI,
}


def parse_city(value: str) -> City:
    key = " ".join(str(value).lower().split())
    if key in CITY_ALIASES:
        return CITY_ALIASES[key]
    for city in City:
        if city.value.lower() == key:
            return city
    raise ValueError(f"Twiggy delivers in {', '.join(City)}; got {value!r}")


def distance_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle (haversine) distance."""
    dlat, dlng = radians(lat2 - lat1), radians(lng2 - lng1)
    a = sin(dlat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlng / 2) ** 2
    return 2 * 6371 * asin(sqrt(a))


def travel_minutes(km: float) -> int:
    return ceil(km / get_settings().rider_speed_kmph * 60)
