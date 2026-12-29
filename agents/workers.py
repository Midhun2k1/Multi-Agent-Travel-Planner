"""Worker agents for flight search, hotel search, and activity planning."""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Tuple

from tools.activity_search import search_live_activities
from tools.flight_search import search_live_flights
from tools.hotel_search import search_live_hotels
from tools.serpapi_client import LiveSearchError
from tools.travel_tools import search_activities, search_flights, search_hotels
from utils import LLMClient

TRACE_RULE = (
    " react_trace must be a list of four strings starting with Thought:, Action:, Observation:, and Decision:."
)


def _find_options(
    llm: LLMClient,
    requirements: Dict[str, Any],
    label: str,
    live_search: Callable[[Dict[str, Any]], List[Dict[str, Any]]],
    sample_search: Callable[[Dict[str, Any], List[Dict[str, Any]]], List[Dict[str, Any]]],
    sample_data: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], str, str | None]:
    """Get options from the live API in live mode, or from sample data in offline mode.

    Live mode never uses sample data: if the API fails, there are no options and a warning.

    Returns:
        Options, their data source ("live" or "sample"), and a warning if the search failed or was empty.
    """
    if llm.demo_mode != "live":
        return sample_search(requirements, sample_data), "sample", None
    try:
        options = live_search(requirements)
    except LiveSearchError as exc:
        warning = f"Live {label} search failed: {exc}."
        print(f"[{label}_search] {warning}")
        return [], "live", warning
    return options, "live", None if options else f"The live {label} search found no results."


class FlightWorker:
    """Worker that searches and explains flight options."""

    def __init__(self, llm: LLMClient, flights: List[Dict[str, Any]]):
        """Create a flight worker.

        Args:
            llm: LLM client wrapper.
            flights: Sample flights, used only in offline mode.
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
        options, data_source, warning = _find_options(
            self.llm, requirements, "flight", search_live_flights, search_flights, self.flights
        )
        if data_source == "live" and options and requirements.get("avoid_red_eye"):
            if all("red-eye" in option["tags"] for option in options):
                warning = "Every flight found is a red-eye, so the avoid-red-eye request could not be met."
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
                "Return JSON with keys: react_trace, recommendation, rationale. Keep every sentence short. "
                "Be concise and choose one best option. Do not invent flights. "
                "recommendation must be an object containing the flight_id of the chosen option."
                + TRACE_RULE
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
            report["worker"] = "flight_search"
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


class HotelWorker:
    """Worker that searches and explains hotel options."""

    def __init__(self, llm: LLMClient, hotels: List[Dict[str, Any]]):
        """Create a hotel worker.

        Args:
            llm: LLM client wrapper.
            hotels: Sample hotels, used only in offline mode.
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
        options, data_source, warning = _find_options(
            self.llm, requirements, "hotel", search_live_hotels, search_hotels, self.hotels
        )
        if not options:
            return {
                "worker": "hotel_search",
                "react_trace": [
                    "Thought: Need destination-matching hotels.",
                    "Action: search_hotels",
                    f"Observation: No matching results found in {data_source} data.",
                    "Decision: Ask the manager to clarify the destination or dates.",
                ],
                "options": [],
                "recommendation": None,
                "rationale": warning or f"No matching hotels were available in {data_source} data.",
                "data_source": data_source,
                "warning": warning,
            }

        if self.llm.demo_mode == "live":
            system_prompt = (
                "You are a hotel-search worker in a travel-planning agent team. "
                "Return JSON with keys: react_trace, recommendation, rationale. Keep every sentence short. "
                "Choose a hotel that respects budget and preferences. Do not invent hotels. "
                "recommendation must be an object containing the exact name of the chosen hotel."
                + TRACE_RULE
            )
            report = self.llm.complete_json(
                system_prompt,
                {"requirements": requirements, "hotel_options": options},
                purpose="hotel worker ranking",
            )
            # Keep prices exactly as searched: the LLM only picks an option.
            choice = report.get("recommendation")
            chosen_name = choice.get("name") if isinstance(choice, dict) else choice
            report["worker"] = "hotel_search"
            report["options"] = options
            report["recommendation"] = next(
                (option for option in options if option["name"] == chosen_name), options[0]
            )
            report["data_source"] = data_source
            report["warning"] = warning
            return report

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
            "data_source": data_source,
            "warning": warning,
        }


class ActivityWorker:
    """Worker that searches and groups activities for the itinerary."""

    def __init__(self, llm: LLMClient, activities: List[Dict[str, Any]]):
        """Create an activity worker.

        Args:
            llm: LLM client wrapper.
            activities: Sample activities, used only in offline mode.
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
        options, data_source, warning = _find_options(
            self.llm, requirements, "activity", search_live_activities, search_activities, self.activities
        )
        if not options:
            return {
                "worker": "activity_planner",
                "react_trace": [
                    "Thought: Need destination-matching activities.",
                    "Action: search_activities",
                    f"Observation: No matching results found in {data_source} data.",
                    "Decision: Ask the manager to clarify the destination or dates.",
                ],
                "options": [],
                "recommendation": [],
                "rationale": warning or f"No matching activities were available in {data_source} data.",
                "data_source": data_source,
                "warning": warning,
            }

        if self.llm.demo_mode == "live":
            system_prompt = (
                "You are an activity-planning worker in a travel-planning agent team. "
                "Return JSON with keys: react_trace, recommendation, rationale. Keep every sentence short. "
                "Recommend a balanced shortlist only from provided activities, "
                "covering every preference and enough for the trip length. "
                "recommendation must be a list of the exact names of the chosen activities."
                + TRACE_RULE
            )
            report = self.llm.complete_json(
                system_prompt,
                {"requirements": requirements, "activity_options": options},
                purpose="activity worker shortlisting",
            )
            # Keep place details exactly as searched: the LLM only picks from the list.
            choices = report.get("recommendation")
            chosen_names = [
                choice.get("name") if isinstance(choice, dict) else choice
                for choice in (choices if isinstance(choices, list) else [])
            ]
            report["worker"] = "activity_planner"
            report["options"] = options
            report["recommendation"] = [o for o in options if o["name"] in chosen_names] or options
            report["data_source"] = data_source
            report["warning"] = warning
            return report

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
            "data_source": data_source,
            "warning": warning,
        }
