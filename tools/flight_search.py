"""Live flight search using Google Flights data through SerpApi.

Docs: https://serpapi.com/google-flights-api
The free plan allows 250 searches per month. Each search_live_flights() call uses one,
except that repeating an identical search within an hour is served free from cache.
"""

from __future__ import annotations

import os
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

import requests

SERPAPI_URL = "https://serpapi.com/search.json"
REQUEST_TIMEOUT_SECONDS = 60

# Well-known cities. For any other city, the manager agent supplies the IATA code.
# A comma-separated value searches several airports at once.
CITY_TO_IATA = {
    "delhi": "DEL", "new delhi": "DEL", "mumbai": "BOM", "bangalore": "BLR",
    "bengaluru": "BLR", "chennai": "MAA", "kolkata": "CCU", "hyderabad": "HYD",
    "ahmedabad": "AMD", "goa": "GOI,GOX", "pune": "PNQ", "kochi": "COK",
    "dubai": "DXB", "singapore": "SIN", "london": "LHR,LGW", "bangkok": "BKK,DMK",
    "tokyo": "HND,NRT", "paris": "CDG,ORY", "new york": "JFK,EWR,LGA",
}


class FlightSearchError(RuntimeError):
    """The live search could not be completed (different from finding no flights)."""


def _to_iata(place: Any, suggested_code: Any = None) -> Optional[str]:
    """Resolve a city name or airport code to IATA code(s)."""
    text = str(place or "").strip()
    # Check the city map first: "Goa" also looks like a code, but GOA is Genoa, Italy.
    if text.lower() in CITY_TO_IATA:
        return CITY_TO_IATA[text.lower()]
    for candidate in (str(suggested_code or "").strip(), text):
        if len(candidate) == 3 and candidate.isascii() and candidate.isalpha():
            return candidate.upper()
    return None


def _parse_time(value: Any) -> Optional[datetime]:
    """Parse the API's local airport time, e.g. "2027-01-28 08:50"."""
    try:
        return datetime.strptime(str(value), "%Y-%m-%d %H:%M")
    except ValueError:
        return None


def _is_red_eye(legs: List[Dict[str, Any]]) -> bool:
    """True if any leg departs 21:00-05:00, lands before 06:00, or lands the next day before 10:00."""
    for leg in legs:
        departs = _parse_time(leg.get("departure_airport", {}).get("time"))
        arrives = _parse_time(leg.get("arrival_airport", {}).get("time"))
        if departs and (departs.hour >= 21 or departs.hour < 5):
            return True
        if arrives and arrives.hour < 6:
            return True
        if departs and arrives and arrives.date() > departs.date() and arrives.hour < 10:
            return True
    return False


def _call_api(params: Dict[str, Any]) -> Dict[str, Any]:
    """Call SerpApi and return its JSON.

    Error messages never include the request URL, because it contains the API key.
    """
    api_key = os.getenv("SERPAPI_API_KEY", "").strip()
    if not api_key:
        raise FlightSearchError("SERPAPI_API_KEY is missing from .env")
    try:
        response = requests.get(
            SERPAPI_URL, params={**params, "api_key": api_key}, timeout=REQUEST_TIMEOUT_SECONDS
        )
    except requests.RequestException as exc:
        raise FlightSearchError(f"could not reach SerpApi ({type(exc).__name__})") from None

    try:
        data = response.json()
    except ValueError:
        raise FlightSearchError(f"SerpApi returned HTTP {response.status_code} without valid JSON") from None

    error = str(data.get("error") or "")
    if response.ok and "returned any results" in error:
        return {}  # A successful search that found no flights.
    if error or not response.ok:
        raise FlightSearchError(f"SerpApi HTTP {response.status_code}: {error or 'unknown error'}")
    return data


def _to_record(
    option: Dict[str, Any], requirements: Dict[str, Any], travellers: int, return_date: str, search_url: Any
) -> Optional[Dict[str, Any]]:
    """Convert one API result to the record format used by the agents."""
    legs = option.get("flights") or []
    total_price = option.get("price")
    if not legs or not total_price:  # Google lists some flights without a fare.
        return None

    departure = legs[0].get("departure_airport", {})
    arrival = legs[-1].get("arrival_airport", {})
    stops = len(legs) - 1
    red_eye = _is_red_eye(legs)
    minutes = int(option.get("total_duration") or 0)
    return {
        "flight_id": " / ".join(str(leg.get("flight_number", "")) for leg in legs),
        "origin": requirements.get("origin"),
        "destination": requirements.get("destination"),
        "origin_airport": departure.get("id"),
        "destination_airport": arrival.get("id"),
        "airline": " / ".join(dict.fromkeys(str(leg.get("airline", "")) for leg in legs)),
        "depart_time": departure.get("time"),
        "arrive_time": arrival.get("time"),
        "duration_hours": round(minutes / 60, 1),
        "stops": stops,
        "layovers": [layover.get("name") for layover in option.get("layovers") or []],
        "return_date": return_date,
        # The API price covers the whole party and both directions. price_inr is per
        # person because estimate_trip_budget() multiplies it by the traveller count.
        "price_inr": round(total_price / travellers),
        "total_price_inr": round(total_price),
        "tags": ["direct" if stops == 0 else f"{stops}-stop", "red-eye" if red_eye else "daytime"],
        "notes": (
            f"Round-trip fare: price_inr is per person, total_price_inr covers {travellers} traveller(s). "
            "Times are for the outbound flight; the return flight is chosen when booking."
        ),
        "source": "live",
        "search_url": search_url,
    }


def _rank(records: List[Dict[str, Any]], avoid_red_eye: bool) -> List[Dict[str, Any]]:
    """Score options on stops, time of day, and price/duration relative to the best available."""
    if not records:
        return []
    cheapest = min(record["price_inr"] for record in records)
    fastest = min(record["duration_hours"] for record in records)
    for record in records:
        score = 4.0 if record["stops"] == 0 else -float(record["stops"])
        if "red-eye" not in record["tags"]:
            score += 3
        score -= 4 * (record["price_inr"] / max(cheapest, 1) - 1)
        score -= (record["duration_hours"] - fastest) / 4
        record["selection_score"] = round(score, 2)

        if record["price_inr"] <= cheapest * 1.1:
            record["tags"].append("budget")
        elif record["price_inr"] <= cheapest * 1.35:
            record["tags"].append("mid-budget")

    # When red-eyes are unwanted, drop them, unless the route has nothing else.
    if avoid_red_eye:
        records = [record for record in records if "red-eye" not in record["tags"]] or records
    return sorted(records, key=lambda record: (-record["selection_score"], record["price_inr"]))


def search_live_flights(requirements: Dict[str, Any], top_k: int = 5) -> List[Dict[str, Any]]:
    """Search live round-trip flights for the requested route and dates.

    Args:
        requirements: Parsed travel requirements, including departure_date (YYYY-MM-DD).
        top_k: Maximum number of results.

    Returns:
        Ranked flight options, or an empty list if the search found none.

    Raises:
        FlightSearchError: If inputs are unusable or the API call fails.
    """
    origin = _to_iata(requirements.get("origin"), requirements.get("origin_iata"))
    destination = _to_iata(requirements.get("destination"), requirements.get("destination_iata"))
    if not origin or not destination:
        raise FlightSearchError("could not work out airport codes for the origin and destination")
    try:
        depart = date.fromisoformat(str(requirements.get("departure_date")))
    except ValueError:
        raise FlightSearchError("departure_date is missing or not YYYY-MM-DD") from None

    travellers = max(int(requirements.get("traveller_count") or 1), 1)
    duration_days = max(int(requirements.get("duration_days") or 4), 1)
    return_date = (depart + timedelta(days=duration_days - 1)).isoformat()

    data = _call_api({
        "engine": "google_flights",
        "type": "1",  # 1 = round trip
        "departure_id": origin,
        "arrival_id": destination,
        "outbound_date": depart.isoformat(),
        "return_date": return_date,
        "adults": travellers,
        "currency": "INR",
        "gl": "in",
        "hl": "en",
    })
    search_url = data.get("search_metadata", {}).get("google_flights_url")
    options = (data.get("best_flights") or []) + (data.get("other_flights") or [])
    records = [_to_record(option, requirements, travellers, return_date, search_url) for option in options]
    return _rank([record for record in records if record], bool(requirements.get("avoid_red_eye")))[:top_k]
