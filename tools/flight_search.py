"""Live flight search using Google Flights data through SerpApi.

Docs: https://serpapi.com/google-flights-api
"""

from __future__ import annotations

import unicodedata
from datetime import date, datetime, timedelta
from math import cos, hypot, radians
from typing import Any, Dict, List, Optional

import airportsdata

from tools.serpapi_client import LiveSearchError, call_serpapi

# Well-known cities. For any other city, the manager agent supplies the IATA code.
# A comma-separated value searches several airports at once.
CITY_TO_IATA = {
    "delhi": "DEL", "new delhi": "DEL", "mumbai": "BOM", "bangalore": "BLR",
    "bengaluru": "BLR", "chennai": "MAA", "kolkata": "CCU", "hyderabad": "HYD",
    "ahmedabad": "AMD", "goa": "GOI,GOX", "pune": "PNQ", "kochi": "COK",
    "dubai": "DXB", "singapore": "SIN", "london": "LHR,LGW", "bangkok": "BKK,DMK",
    "tokyo": "HND,NRT", "paris": "CDG,ORY", "new york": "JFK,EWR,LGA",
}

AIRPORTS = airportsdata.load("IATA")
MAX_AIRPORT_DISTANCE_KM = 150


def _plain(text: str) -> str:
    """Lowercase text without accents, so "Kōchi" matches "Kochi"."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(char for char in decomposed if not unicodedata.combining(char)).strip().lower()


def _distance_km(first: Dict[str, Any], second: Dict[str, Any]) -> float:
    """Approximate distance between two airports, accurate enough for nearby ones."""
    lat_km = (first["lat"] - second["lat"]) * 111
    lon_km = (first["lon"] - second["lon"]) * 111 * cos(radians(first["lat"]))
    return hypot(lat_km, lon_km)


def _correct_airport(city: str, code: str) -> str:
    """Fix an airport code the LLM got wrong, such as Kagoshima (KOJ) for Kochi, Japan.

    The code is replaced only if exactly one airport in the same country carries the city's
    name and the suggested one is far away from it.
    """
    suggested = AIRPORTS.get(code)
    name = _plain(city)
    if not suggested or not name:
        return code
    matches = [
        airport for airport in AIRPORTS.values()
        if airport["country"] == suggested["country"]
        and (_plain(airport["city"]) == name or _plain(airport["name"]).startswith(f"{name} "))
    ]
    if len(matches) == 1 and _distance_km(suggested, matches[0]) > MAX_AIRPORT_DISTANCE_KM:
        return matches[0]["iata"]
    return code


def _to_iata(place: Any, suggested_code: Any = None) -> Optional[str]:
    """Resolve a city name or airport code to IATA code(s)."""
    text = str(place or "").strip()
    suggested = str(suggested_code or "").strip().upper()
    if not (len(suggested) == 3 and suggested.isascii() and suggested.isalpha()):
        suggested = ""

    city, _, region = text.partition(",")  # "Kochi, Japan" -> "Kochi" and "Japan"
    known = CITY_TO_IATA.get(city.strip().lower())
    # Several cities can share a name. If a country was given and the suggested airport is not one
    # of ours, it is a different city, such as Kochi in Japan.
    # The map wins otherwise: "Goa" looks like a code, but GOA is Genoa, Italy.
    is_other_city = region.strip() and suggested and suggested != city.strip().upper()
    if known and (suggested in known.split(",") or not is_other_city):
        return known
    if suggested:
        return _correct_airport(city, suggested)
    return text.upper() if len(text) == 3 and text.isascii() and text.isalpha() else None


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
        LiveSearchError: If inputs are unusable or the API call fails.
    """
    origin = _to_iata(requirements.get("origin"), requirements.get("origin_iata"))
    destination = _to_iata(requirements.get("destination"), requirements.get("destination_iata"))
    if not origin or not destination:
        raise LiveSearchError("could not work out airport codes for the origin and destination")
    try:
        depart = date.fromisoformat(str(requirements.get("departure_date")))
    except ValueError:
        raise LiveSearchError("departure_date is missing or not YYYY-MM-DD") from None

    travellers = max(int(requirements.get("traveller_count") or 1), 1)
    duration_days = max(int(requirements.get("duration_days") or 4), 1)
    return_date = (depart + timedelta(days=duration_days - 1)).isoformat()

    data = call_serpapi({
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
