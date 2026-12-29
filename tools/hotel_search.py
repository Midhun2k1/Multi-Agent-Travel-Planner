"""Live hotel search using Google Hotels data through SerpApi.

Docs: https://serpapi.com/google-hotels-api
"""

from __future__ import annotations

from datetime import date, timedelta
from statistics import median
from typing import Any, Dict, List, Optional

from tools.serpapi_client import LiveSearchError, call_serpapi


def _to_record(item: Dict[str, Any], destination: str, nights: int, guests: int) -> Optional[Dict[str, Any]]:
    """Convert one API result to the record format used by the agents."""
    per_night = (item.get("rate_per_night") or {}).get("extracted_lowest")
    total = (item.get("total_rate") or {}).get("extracted_lowest")
    if not per_night or not total:
        return None
    return {
        "name": item.get("name"),
        "destination": destination,
        "type": item.get("type"),
        "hotel_class": item.get("extracted_hotel_class"),
        "rating": item.get("overall_rating"),
        "reviews": item.get("reviews"),
        "nights": nights,
        "price_per_night_inr": round(per_night),
        "total_price_inr": round(total),
        "amenities": (item.get("amenities") or [])[:8],
        "nearby_places": [place.get("name") for place in item.get("nearby_places") or []],
        "check_in_time": item.get("check_in_time"),
        "check_out_time": item.get("check_out_time"),
        "notes": f"{item.get('description') or ''} Price is for the whole stay for {guests} guest(s).".strip(),
        "link": item.get("link"),
        "source": "live",
    }


def _rank(records: List[Dict[str, Any]], hotel_budget: int, budget_level: str) -> List[Dict[str, Any]]:
    """Score hotels on guest rating, budget fit, and price relative to the other results."""
    if not records:
        return []
    typical_price = median(record["total_price_inr"] for record in records)
    price_weight = 4 if budget_level == "budget" else 2
    for record in records:
        score = 4 * float(record["rating"] or 3)
        score -= price_weight * (record["total_price_inr"] / typical_price - 1)
        if hotel_budget:
            score += 5 if record["total_price_inr"] <= hotel_budget else -5
        if int(record["reviews"] or 0) >= 500:  # A rating from few reviews is less reliable.
            score += 1
        record["selection_score"] = round(score, 2)
    return sorted(records, key=lambda record: (-record["selection_score"], record["total_price_inr"]))


def search_live_hotels(requirements: Dict[str, Any], top_k: int = 5) -> List[Dict[str, Any]]:
    """Search live hotel prices for the destination and dates.

    Args:
        requirements: Parsed travel requirements, including departure_date (YYYY-MM-DD).
        top_k: Maximum number of results.

    Returns:
        Ranked hotel options, or an empty list if the search found none.

    Raises:
        LiveSearchError: If inputs are unusable or the API call fails.
    """
    destination = str(requirements.get("destination") or "").strip()
    if not destination:
        raise LiveSearchError("the destination is missing")
    try:
        check_in = date.fromisoformat(str(requirements.get("departure_date")))
    except ValueError:
        raise LiveSearchError("departure_date is missing or not YYYY-MM-DD") from None

    nights = max(int(requirements.get("duration_days") or 4) - 1, 1)
    guests = max(int(requirements.get("traveller_count") or 1), 1)
    hotel_budget = int(requirements.get("hotel_budget_inr") or 0)
    params = {
        "engine": "google_hotels",
        "q": f"hotels in {destination}",
        "check_in_date": check_in.isoformat(),
        "check_out_date": (check_in + timedelta(days=nights)).isoformat(),
        "adults": guests,
        "currency": "INR",
        "gl": "in",
        "hl": "en",
    }

    def fetch(search_params: Dict[str, Any]) -> List[Dict[str, Any]]:
        items = call_serpapi(search_params).get("properties") or []
        records = [_to_record(item, destination, nights, guests) for item in items]
        return [record for record in records if record]

    # max_price is per night. If nothing fits the budget, show the closest options instead.
    records = fetch({**params, "max_price": hotel_budget // nights}) if hotel_budget else fetch(params)
    if hotel_budget and not records:
        records = fetch(params)
    return _rank(records, hotel_budget, str(requirements.get("budget_level") or "").lower())[:top_k]
