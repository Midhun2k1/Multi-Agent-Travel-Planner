"""Live activity search using Google Maps data through SerpApi.

Docs: https://serpapi.com/google-maps-api
Google Maps does not provide ticket prices, so cost_inr is always None (unknown).
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from itertools import zip_longest
from math import log10
from typing import Any, Dict, List

from tools.serpapi_client import LiveSearchError, call_serpapi_cached

CACHE_DAYS = 7  # Places rarely change, so repeat trips to a city use no new searches.
FOOD_WORDS = ("food", "cuisine", "restaurant", "dining", "eating", "street eats")
MIN_RATING = 4.0


def _build_queries(destination: str, preferences: List[str]) -> Dict[str, str]:
    """Build one sightseeing search for all preferences, plus one for food if wanted.

    Food has its own search because a combined one returns almost no food places.
    """
    food = [item for item in preferences if any(word in item.lower() for word in FOOD_WORDS)]
    others = [item for item in preferences if item not in food]
    purpose = f"places to visit for {', '.join(others)}" if others else "tourist attractions"
    queries = {"sightseeing": f"top {purpose} in {destination}"}
    if food:
        queries["food"] = f"best local food in {destination}"
    return queries


def _search_places(query: str, tag: str, destination: str) -> List[Dict[str, Any]]:
    """Run one search and return well-rated places, best first."""
    data = call_serpapi_cached(
        {"engine": "google_maps", "type": "search", "q": query, "gl": "in", "hl": "en"}, CACHE_DAYS
    )
    places = data.get("local_results") or []
    if not places and data.get("place_results"):  # Returned when only one place matches.
        places = [data["place_results"]]

    records = []
    for place in places:
        rating = float(place.get("rating") or 0)
        if not place.get("title") or rating < MIN_RATING:
            continue
        category = place.get("type")
        records.append({
            "name": place["title"],
            "destination": destination,
            "area": place.get("address"),
            "category": category[0] if isinstance(category, list) and category else category,
            "rating": rating,
            "reviews": int(place.get("reviews") or 0),
            "opening_hours": place.get("operating_hours"),
            "cost_inr": None,
            "tags": [tag],
            "notes": place.get("description") or "",
            "source": "live",
            # Review count matters, so a 5.0 from ten people does not beat a famous landmark.
            "selection_score": round(rating * log10(int(place.get("reviews") or 0) + 1), 2),
        })
    return sorted(records, key=lambda record: -record["selection_score"])


def search_live_activities(requirements: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Search live places to visit that match the traveller's preferences.

    Args:
        requirements: Parsed travel requirements.

    Returns:
        Places alternating between sightseeing and food (about two per day), or an empty list.

    Raises:
        LiveSearchError: If the destination is missing or an API call fails.
    """
    destination = str(requirements.get("destination") or "").strip()
    if not destination:
        raise LiveSearchError("the destination is missing")
    preferences = requirements.get("preferences") or []
    if isinstance(preferences, str):
        preferences = [preferences]
    queries = _build_queries(destination, [str(preference) for preference in preferences])

    with ThreadPoolExecutor(max_workers=len(queries)) as pool:
        groups = list(pool.map(lambda item: _search_places(item[1], item[0], destination), queries.items()))

    # Take one from each search in turn, so neither fills the list.
    activities: Dict[str, Dict[str, Any]] = {}
    for row in zip_longest(*groups):
        for place in filter(None, row):
            existing = activities.setdefault(place["name"], place)
            if existing is not place:
                existing["tags"] = list(dict.fromkeys(existing["tags"] + place["tags"]))
    top_k = min(max(int(requirements.get("duration_days") or 4) * 2, 6), 14)
    return list(activities.values())[:top_k]
