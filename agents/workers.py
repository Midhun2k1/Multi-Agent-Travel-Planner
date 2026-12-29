"""Worker agents for flight search, hotel search, and activity planning."""

from __future__ import annotations

from typing import Any, Dict, List, Tuple

from tools.flight_search import FlightSearchError, search_live_flights
from tools.travel_tools import search_activities, search_flights, search_hotels
from utils import LLMClient


class FlightWorker:
    """Worker that searches and explains flight options."""

    def __init__(self, llm: LLMClient, flights: List[Dict[str, Any]]):
        """Create a flight worker.

        Args:
            llm: LLM client wrapper.
            flights: Sample flights, used offline or if the live API fails.
        """
        self.llm = llm
        self.flights = flights

    def run(self, requirements: Dict[str, Any]) -> Dict[str, Any]:
        """Search flights and return a worker report.

        Args:
            requirements: Parsed travel requirements.

        Returns:
            Worker output containing ReAct trace, options, and recommendation.
        """
        options, data_source, warning = self._find_options(requirements)
        if not options:
            return {
                "worker": "flight_search",
                "react_trace": [
                    "Thought: Need route-matching flights.",
                    "Action: search_flights",
                    f"Observation: No matching flights found in {data_source} data.",
                    "Decision: Ask the manager to clarify origin, destination, or dates.",
                ],
                "options": [],
                "recommendation": None,
                "rationale": warning or f"No matching flights were available in {data_source} data.",
                "data_source": data_source,
                "warning": warning,
            }

        if self.llm.demo_mode == "live":
            system_prompt = (
                "You are a flight-search worker in a travel-planning agent team. "
                "Return JSON with keys: worker, react_trace, options, recommendation, rationale. "
                "Be concise and choose one best option. Do not invent flights. "
                "recommendation must be an object containing the flight_id of the chosen option."
            )
            report = self.llm.complete_json(
                system_prompt,
                {
                    "requirements": requirements,
                    "flight_options": options,
                    "data_source": data_source,
                    "warning": warning,
                },
                purpose="flight worker ranking",
            )
            # Keep fares and times exactly as searched: the LLM only picks an option.
            choice = report.get("recommendation")
            chosen_id = choice.get("flight_id") if isinstance(choice, dict) else choice
            report["options"] = options
            report["recommendation"] = next(
                (option for option in options if option["flight_id"] == chosen_id), options[0]
            )
            report["data_source"] = data_source
            report["warning"] = warning
            return report

        best = options[0]
        return {
            "worker": "flight_search",
            "react_trace": [
                "Thought: Need flights that match route and hard constraints.",
                "Action: search_flights(origin, destination, avoid_red_eye)",
                f"Observation: Found {len(options)} candidate option(s).",
                f"Decision: Recommend {best['flight_id']} because it best balances constraints and cost.",
            ],
            "options": options,
            "recommendation": best,
            "rationale": best.get("notes", "Best-ranked option from local flight search."),
            "data_source": data_source,
            "warning": warning,
        }

    def _find_options(self, requirements: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], str, str | None]:
        """Get flight options from the live API, or from sample data.

        Args:
            requirements: Parsed travel requirements.

        Returns:
            Options, their data source ("live" or "sample"), and a warning if the API failed
            or the avoid-red-eye request could not be met.
        """
        if self.llm.demo_mode != "live":
            return search_flights(requirements, self.flights), "sample", None
        try:
            options = search_live_flights(requirements)
            warning = None
            if requirements.get("avoid_red_eye") and options and all("red-eye" in o["tags"] for o in options):
                warning = "Every flight found is a red-eye, so the avoid-red-eye request could not be met."
            return options, "live", warning
        except FlightSearchError as exc:
            warning = f"Live flight search failed: {exc}. Any flights shown are SAMPLE data, not real fares."
            print(f"[flight_search] {warning}")
            options = [
                {**flight, "source": "sample", "notes": f"SAMPLE DATA, not a real fare. {flight.get('notes', '')}"}
                for flight in search_flights(requirements, self.flights)
            ]
            return options, "sample", warning


class HotelWorker:
    """Worker that searches and explains hotel options."""

    def __init__(self, llm: LLMClient, hotels: List[Dict[str, Any]]):
        """Create a hotel worker.

        Args:
            llm: LLM client wrapper.
            hotels: Local hotel data.
        """
        self.llm = llm
        self.hotels = hotels

    def run(self, requirements: Dict[str, Any]) -> Dict[str, Any]:
        """Search hotels and return a worker report.

        Args:
            requirements: Parsed travel requirements.

        Returns:
            Worker output containing ReAct trace, options, and recommendation.
        """
        options = search_hotels(requirements, self.hotels)
        if not options:
            return {
                "worker": "hotel_search",
                "react_trace": [
                    "Thought: Need destination-matching hotels.",
                    "Action: search_hotels",
                    "Observation: No matching local records found.",
                    "Decision: Ask the manager to clarify destination or expand data.",
                ],
                "options": [],
                "recommendation": None,
                "rationale": "No matching hotels were available in the local dataset.",
            }

        if self.llm.demo_mode == "live":
            system_prompt = (
                "You are a hotel-search worker in a travel-planning agent team. "
                "Return JSON with keys: worker, react_trace, options, recommendation, rationale. "
                "Choose a hotel that respects budget and preferences. Do not invent hotels."
            )
            return self.llm.complete_json(
                system_prompt,
                {"requirements": requirements, "hotel_options": options},
                purpose="hotel worker ranking",
            )

        budget = int(requirements.get("hotel_budget_inr") or 0)
        best = options[0]
        budget_phrase = "within budget" if budget and best["total_price_inr"] <= budget else "best trade-off available"
        return {
            "worker": "hotel_search",
            "react_trace": [
                "Thought: Need hotel options matching destination, budget, and preferences.",
                "Action: search_hotels(destination, hotel_budget, preferences)",
                f"Observation: Found {len(options)} candidate option(s).",
                f"Decision: Recommend {best['name']} as the {budget_phrase}.",
            ],
            "options": options,
            "recommendation": best,
            "rationale": best.get("notes", "Best-ranked option from local hotel search."),
        }


class ActivityWorker:
    """Worker that searches and groups activities for the itinerary."""

    def __init__(self, llm: LLMClient, activities: List[Dict[str, Any]]):
        """Create an activity worker.

        Args:
            llm: LLM client wrapper.
            activities: Local activity data.
        """
        self.llm = llm
        self.activities = activities

    def run(self, requirements: Dict[str, Any]) -> Dict[str, Any]:
        """Search activities and return a worker report.

        Args:
            requirements: Parsed travel requirements.

        Returns:
            Worker output containing ReAct trace, options, and recommendation.
        """
        options = search_activities(requirements, self.activities)
        if not options:
            return {
                "worker": "activity_planner",
                "react_trace": [
                    "Thought: Need destination-matching activities.",
                    "Action: search_activities",
                    "Observation: No matching local records found.",
                    "Decision: Ask the manager to clarify destination or expand data.",
                ],
                "options": [],
                "recommendation": [],
                "rationale": "No matching activities were available in the local dataset.",
            }

        if self.llm.demo_mode == "live":
            system_prompt = (
                "You are an activity-planning worker in a travel-planning agent team. "
                "Return JSON with keys: worker, react_trace, options, recommendation, rationale. "
                "Recommend a balanced shortlist only from provided activities."
            )
            return self.llm.complete_json(
                system_prompt,
                {"requirements": requirements, "activity_options": options},
                purpose="activity worker shortlisting",
            )

        selected = options[: min(len(options), 5)]
        return {
            "worker": "activity_planner",
            "react_trace": [
                "Thought: Need activities that match trip preferences and fit across days.",
                "Action: search_activities(destination, preferences)",
                f"Observation: Found {len(options)} candidate activity option(s).",
                "Decision: Shortlist the strongest matches and leave room for pacing.",
            ],
            "options": options,
            "recommendation": selected,
            "rationale": "Selected activities maximise overlap with stated preferences while keeping variety.",
        }
