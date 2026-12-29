"""Small web API that lets the React frontend run the travel-planner agents.

Run: python server.py, then open http://localhost:8000
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from typing import Any, AsyncIterator, Dict, List

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from agents.manager import PlanningCancelled
from main import run_pipeline
from utils import PROJECT_ROOT

FRONTEND_BUILD = PROJECT_ROOT / "frontend" / "dist"

app = FastAPI(title="Travel Planner")


class PlanRequest(BaseModel):
    """The trip description typed by the user."""

    request: str = Field(min_length=5, max_length=1000)


def _as_text_list(value: Any) -> List[str]:
    """Turn the LLM's notes into a list of strings, whatever shape it returned."""
    if not value:
        return []
    if isinstance(value, dict):
        value = [f"{str(key).replace('_', ' ')}: {item}" for key, item in value.items()]
    return [str(item) for item in value] if isinstance(value, list) else [str(value)]


def _pick(selected: Any, key: str, report: Dict[str, Any]) -> Dict[str, Any] | None:
    """Find the plan's chosen option in the search results, so prices are never the LLM's copy."""
    chosen = selected.get(key) if isinstance(selected, dict) else selected
    options = report.get("options") or []
    return next((option for option in options if option.get(key) == chosen), report.get("recommendation"))


def _build_days(daily_plan: Any, places: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Convert the daily plan to one fixed shape and add details of the places found."""
    if isinstance(daily_plan, dict):
        daily_plan = [
            {"title": str(label), **(day if isinstance(day, dict) else {"activities": day})}
            for label, day in daily_plan.items()
        ]
    details = {place.get("name"): place for place in places}
    days = []
    for number, day in enumerate(daily_plan if isinstance(daily_plan, list) else [], start=1):
        if not isinstance(day, dict):
            day = {"activities": day}
        items = day.get("activities") or []
        activities = []
        for item in items if isinstance(items, list) else [items]:
            item = item if isinstance(item, dict) else {"name": str(item)}
            name = item.get("name") or item.get("activity") or ""
            place = details.get(name, {})
            activities.append({
                "name": name,
                "time": item.get("time") or item.get("best_time"),
                "notes": item.get("notes") or item.get("why_it_fits") or place.get("notes"),
                "area": place.get("area"),
                "rating": place.get("rating"),
            })
        days.append({
            "title": f"Day {number}",
            "subtitle": day.get("date") or day.get("focus"),
            "activities": activities,
        })
    return days


def build_view(result: Dict[str, Any]) -> Dict[str, Any]:
    """Reduce the full pipeline result to what the page shows.

    Args:
        result: Output of run_pipeline().

    Returns:
        Trip summary, flight, hotel, days, costs, warnings, and assumptions.
    """
    requirements, workers, final = result["requirements"], result["worker_outputs"], result["final_output"]
    itinerary = final.get("final_itinerary")
    itinerary = itinerary if isinstance(itinerary, dict) else {}
    travellers = max(int(requirements.get("traveller_count") or 1), 1)

    flight = _pick(itinerary.get("selected_flight"), "flight_id", workers["flight"])
    hotel = _pick(itinerary.get("selected_hotel"), "name", workers["hotel"])
    flight_cost = (flight.get("total_price_inr") or flight["price_inr"] * travellers) if flight else None
    hotel_cost = hotel.get("total_price_inr") if hotel else None
    return {
        "trip": {
            "origin": requirements.get("origin"),
            "destination": requirements.get("destination"),
            "departure_date": requirements.get("departure_date"),
            "days": requirements.get("duration_days"),
            "travellers": travellers,
        },
        "is_sample": workers["flight"].get("data_source") == "sample",
        "flight": flight,
        "hotel": hotel,
        "days": _build_days(itinerary.get("daily_plan"), workers["activities"].get("options") or []),
        "costs": {
            "flight": flight_cost,
            "hotel": hotel_cost,
            "total": (flight_cost or 0) + (hotel_cost or 0),
        },
        "warnings": _as_text_list(final.get("warnings")),
        "assumptions": _as_text_list(requirements.get("assumptions")),
    }


@app.post("/api/plan")
async def create_plan(body: PlanRequest, http_request: Request) -> StreamingResponse:
    """Run the agents and stream one JSON object per line.

    Each line has a type: "step" for live progress, then one final "plan" or "error".
    Planning stops early if the user cancels, which closes the connection.
    """
    loop = asyncio.get_running_loop()
    events: asyncio.Queue[Dict[str, Any]] = asyncio.Queue()
    cancelled = threading.Event()

    def send(event: Dict[str, Any]) -> None:
        loop.call_soon_threadsafe(events.put_nowait, event)

    def on_step(agent: str, kind: str, text: str) -> None:
        send({"type": "step", "agent": agent, "kind": kind, "text": text})

    def work() -> None:
        try:
            result = run_pipeline(body.request, should_stop=cancelled.is_set, on_step=on_step)
            send({"type": "plan", "plan": build_view(result)})
        except PlanningCancelled:
            logging.getLogger("uvicorn.error").info("Trip planning cancelled by the user")
        except Exception:
            # Details go to the terminal only, since they may include private settings.
            logging.exception("Trip planning failed")
            send({"type": "error", "detail": "Could not create the plan. Check the server terminal for details."})

    async def stream() -> AsyncIterator[str]:
        loop.run_in_executor(None, work)
        try:
            while not await http_request.is_disconnected():
                try:
                    event = await asyncio.wait_for(events.get(), timeout=0.5)
                except asyncio.TimeoutError:
                    continue
                yield json.dumps(event, ensure_ascii=False) + "\n"
                if event["type"] != "step":
                    return
        finally:
            cancelled.set()

    return StreamingResponse(stream(), media_type="application/x-ndjson")


if FRONTEND_BUILD.exists():
    app.mount("/", StaticFiles(directory=FRONTEND_BUILD, html=True))


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000)
