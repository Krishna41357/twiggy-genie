"""Closed vocabularies. These become Postgres enums and JSON-schema enums in the MCP tools."""

from enum import StrEnum


class Diet(StrEnum):
    """What a user eats."""

    VEG = "veg"
    JAIN = "jain"
    EGGETARIAN = "eggetarian"
    NONVEG = "nonveg"


class VegType(StrEnum):
    """What a dish is made of (the dataset's `veg_type`)."""

    VEG = "veg"
    EGG = "egg"
    NONVEG = "nonveg"


class Allergen(StrEnum):
    DAIRY = "dairy"
    EGG = "egg"
    GLUTEN = "gluten"
    PEANUT = "peanut"
    SHELLFISH = "shellfish"
    SOY = "soy"
    TREE_NUT = "tree_nut"


class City(StrEnum):
    BENGALURU = "Bengaluru"
    CHENNAI = "Chennai"
    DELHI = "Delhi"
    HYDERABAD = "Hyderabad"
    MUMBAI = "Mumbai"
    PUNE = "Pune"


class Cuisine(StrEnum):
    BIRYANI = "Biryani"
    CHINESE = "Chinese"
    DESSERTS = "Desserts"
    HEALTHY = "Healthy"
    NORTH_INDIAN = "North Indian"
    SEAFOOD = "Seafood"
    SOUTH_INDIAN = "South Indian"
    STREET_FOOD = "Street Food"


class SortBy(StrEnum):
    RELEVANCE = "relevance"
    ETA = "eta"
    RATING = "rating"
    PRICE = "price"


class OrderStatus(StrEnum):
    PLACED = "PLACED"
    ACCEPTED = "ACCEPTED"
    PREPARING = "PREPARING"
    OUT_FOR_DELIVERY = "OUT_FOR_DELIVERY"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


class GroupStatus(StrEnum):
    OPEN = "OPEN"  # friends can add dishes
    CLOSED = "CLOSED"  # the host stopped it or placed the order
    CANCELLED = "CANCELLED"


class DishLabel(StrEnum):
    """When a dish suits: a part of the day or a kind of weather. Used by data/dish_labels.json."""

    BREAKFAST = "breakfast"
    LUNCH = "lunch"
    SNACKS = "snacks"
    DINNER = "dinner"
    LATE_NIGHT = "late_night"
    RAINY = "rainy"
    HOT = "hot"
    COLD = "cold"


class ErrorCode(StrEnum):
    """Every refusal the server can give. Agents and evals branch on these, not on prose."""

    ALLERGEN_CONFLICT = "ALLERGEN_CONFLICT"
    DIET_CONFLICT = "DIET_CONFLICT"
    RESTAURANT_CLOSED = "RESTAURANT_CLOSED"
    OUT_OF_DELIVERY_AREA = "OUT_OF_DELIVERY_AREA"
    DIFFERENT_RESTAURANT = "DIFFERENT_RESTAURANT"
    QUANTITY_LIMIT = "QUANTITY_LIMIT"
    CART_EMPTY = "CART_EMPTY"
    CONFIRMATION_INVALID = "CONFIRMATION_INVALID"
    CONFIRMATION_EXPIRED = "CONFIRMATION_EXPIRED"
    CONFIRMATION_USED = "CONFIRMATION_USED"
    CART_CHANGED = "CART_CHANGED"
    HIGH_VALUE_CONFIRMATION_REQUIRED = "HIGH_VALUE_CONFIRMATION_REQUIRED"
    CANNOT_CANCEL = "CANNOT_CANCEL"
    GROUP_CLOSED = "GROUP_CLOSED"
    GROUP_FULL = "GROUP_FULL"
    NAME_TAKEN = "NAME_TAKEN"
    NOT_FOUND = "NOT_FOUND"
    EMAIL_TAKEN = "EMAIL_TAKEN"
    BAD_CREDENTIALS = "BAD_CREDENTIALS"
    UNAUTHENTICATED = "UNAUTHENTICATED"
    CHAT_BUSY = "CHAT_BUSY"
    RATE_LIMITED = "RATE_LIMITED"
