"""Manager agent that orchestrates the travel-planning worker team."""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta
from typing import Any, Callable, Dict, List

from agents.critic import ItineraryCritic
from agents.workers import ActivityWorker, FlightWorker, HotelWorker
from tools.travel_tools import estimate_trip_budget, load_travel_data
from utils import LLMClient, compact_reports

DEFAULT_DAYS_UNTIL_DEPARTURE = 30

GROUNDING_RULES = (
    " You cannot contact the traveller: never say anything was confirmed with them, and keep every "
    "assumption from the requirements listed as an assumption. "
    "Never invent a return flight number or time; say the return flight is chosen when booking. "
    "For flights, price_inr is per person and total_price_inr is for the whole party. "
    "A flight tagged red-eye is a red-eye whatever its departure time: never say it avoids red-eye travel. "
    "Use only flights, hotels, and activities from the worker outputs, by their exact names. If a worker "
    "found none, say so and leave that part unplanned instead of suggesting your own. "
    "An activity cost_inr of null means the price is unknown: never estimate it or call it free, "
    "leave it out of the budget total, and say activity costs are not included. "
    "If a worker reports a warning, repeat it clearly in the plan."
)

# The LLM returns only its choices. _fill_plan() adds prices and details, which is faster than
# having the LLM copy them and avoids copying mistakes.
PLAN_FORMAT = (
    " flight_id and hotel_name are the exact flight_id and name of the chosen options, or null if there "
    "are none. daily_plan must be a list with one object per day: {date, activities}. activities is a list "
    "of {name, time}, where name is the exact activity name and time is like 10:00 or null. "
    "tradeoffs and assumptions are lists of short sentences. "
    "Use each activity at most once in the whole trip. When enough activities are available, plan 2 or 3 "
    "on each full day, and only what fits around the flights on the first and last day."
)

# Receives live progress as (agent, kind, text). kind is start, trace, result, or warning.
StepCallback = Callable[[str, str, str], None]


class PlanningCancelled(Exception):
    """The user cancelled before the plan was finished."""


class TravelPlannerManager:
    """Manager-worker travel planner with Reflexion refinement."""

    def __init__(self, llm: LLMClient, travel_data: Dict[str, List[Dict[str, Any]]] | None = None):
        """Create the manager and its workers.

        Args:
            llm: LLM client wrapper.
            travel_data: Optional sample data for offline mode. Live mode ignores it, because each
                worker fetches its own data from an API.
        """
        self.llm = llm
        if llm.demo_mode == "live":
            self.travel_data = {"flights": [], "hotels": [], "activities": []}
        else:
            self.travel_data = travel_data or load_travel_data()
        self.flight_worker = FlightWorker(llm, self.travel_data["flights"])
        self.hotel_worker = HotelWorker(llm, self.travel_data["hotels"])
        self.activity_worker = ActivityWorker(llm, self.travel_data["activities"])
        self.critic = ItineraryCritic(llm)

    def parse_request(self, user_request: str) -> Dict[str, Any]:
        """Extract structured requirements from a free-text travel request.

        Args:
            user_request: Natural-language trip request.

        Returns:
            Structured travel requirements used by workers.
        """
        if self.llm.demo_mode == "live":
            system_prompt = (
                "You are the manager agent for a travel-planning team. "
                f"Today is {date.today().isoformat()}. "
                "Extract requirements from a user request. Return JSON with keys: "
                "origin, destination, origin_iata, destination_iata, departure_date, duration_days, traveller_count, budget_level, "
                "hotel_budget_inr, avoid_red_eye, preferences, assumptions, missing_information. "
                "Use null for unknown values and do not invent precise budgets unless stated. "
                "origin and destination are city names, keeping the state or country if the user gave one, "
                "such as 'Kochi, Japan'; origin_iata and destination_iata are the "
                "3-letter code of each city's main airport. departure_date is YYYY-MM-DD, "
                "or null if the user gave no date."
            )
            requirements = self.llm.complete_json(
                system_prompt,
                {"user_request": user_request},
                purpose="manager requirement extraction",
            )
            return self._ensure_departure_date(requirements)

        return self._offline_parse_request(user_request)

    @staticmethod
    def _ensure_departure_date(requirements: Dict[str, Any]) -> Dict[str, Any]:
        """Fill in a departure date if the user gave none, since live search needs one.

        Args:
            requirements: Extracted travel requirements.

        Returns:
            Requirements with a valid, non-past departure_date.
        """
        try:
            is_usable = date.fromisoformat(str(requirements.get("departure_date"))) >= date.today()
        except ValueError:
            is_usable = False
        if not is_usable:
            default_date = (date.today() + timedelta(days=DEFAULT_DAYS_UNTIL_DEPARTURE)).isoformat()
            requirements["departure_date"] = default_date
            assumptions = requirements.get("assumptions") or []
            if not isinstance(assumptions, list):
                assumptions = [assumptions]
            requirements["assumptions"] = assumptions + [
                f"No usable departure date was given, so {default_date} was assumed."
            ]
        return requirements

    def _offline_parse_request(self, user_request: str) -> Dict[str, Any]:
        """Parse a request with simple classroom-safe heuristics.

        Args:
            user_request: Natural-language trip request.

        Returns:
            Structured requirements.
        """
        text = user_request.lower()
        known_cities = ["Mumbai", "Delhi", "Bengaluru", "Singapore", "Dubai"]
        origin = None
        destination = None

        from_match = re.search(r"from\s+([a-zA-Z ]+?)(?:,[a-zA-Z ,]+?)?\s+to\s+([a-zA-Z ]+?)(?:\s+for|\s+with|\.|,|$)", user_request, re.IGNORECASE)
        if from_match:
            origin_raw = from_match.group(1).strip()
            destination_raw = from_match.group(2).strip()
            origin = next((city for city in known_cities if city.lower() in origin_raw.lower()), origin_raw.title())
            destination = next((city for city in known_cities if city.lower() in destination_raw.lower()), destination_raw.title())
        else:
            for city in known_cities:
                if city.lower() in text:
                    if city in ["Singapore", "Dubai"]:
                        destination = city
                    elif origin is None:
                        origin = city

        duration_match = re.search(r"(\d+)\s*-\s*day|(\d+)\s+day", text)
        duration_days = int(next(group for group in duration_match.groups() if group)) if duration_match else 4

        traveller_match = re.search(r"for\s+(\d+)\s+(people|person|travellers|travelers)", text)
        traveller_count = int(traveller_match.group(1)) if traveller_match else (2 if "two" in text else 1)

        budget_match = re.search(r"(?:hotel budget|hotel.*under|hotel.*below|under|below)\s*(?:₹|rs\.?|inr)?\s*([0-9,]+)", text)
        hotel_budget = int(budget_match.group(1).replace(",", "")) if budget_match else None

        preference_aliases = {
            "food": ["food", "foods", "hawker", "dining", "local food"],
            "culture": ["culture", "cultural", "heritage", "museum", "temple", "historic", "history"],
            "views": ["views", "city views", "skyline", "landmark", "photo"],
            "shopping": ["shopping", "shop"],
            "family": ["family", "kids", "children"],
            "nature": ["nature", "garden", "parks"],
            "local": ["local"],
            "metro": ["metro", "mrt", "public transport"],
        }
        preferences = []
        for canonical_tag, aliases in preference_aliases.items():
            if any(alias in text for alias in aliases):
                preferences.append(canonical_tag)

        return {
            "origin": origin or "Mumbai",
            "destination": destination or "Singapore",
            "duration_days": duration_days,
            "traveller_count": traveller_count,
            "budget_level": "mid-budget" if "mid-budget" in text else ("budget" if "budget" in text else "flexible"),
            "hotel_budget_inr": hotel_budget,
            "avoid_red_eye": "avoid red-eye" in text or "avoid redeye" in text or "no red-eye" in text,
            "preferences": list(dict.fromkeys(preferences or ["food", "culture", "views"])),
            "assumptions": [
                "Local sample data simulates travel APIs.",
                "Prices are teaching estimates, not live market quotes.",
                "The final plan prioritises constraints before nice-to-have preferences.",
            ],
            "missing_information": [],
        }

    def run_workers(
        self,
        requirements: Dict[str, Any],
        before_each: Callable[[str], None] = lambda name: None,
        after_each: Callable[[str, Dict[str, Any]], None] = lambda name, report: None,
    ) -> Dict[str, Dict[str, Any]]:
        """Run all specialist workers at the same time.

        Args:
            requirements: Structured travel requirements.
            before_each: Called with each worker name before any starts. It can raise an error to stop early.
            after_each: Called with the worker name and its report as each one finishes.

        Returns:
            Mapping of worker names to reports.
        """
        workers = {"flight": self.flight_worker, "hotel": self.hotel_worker, "activities": self.activity_worker}
        for name in workers:
            before_each(name)
        reports = {}
        with ThreadPoolExecutor(max_workers=len(workers)) as pool:
            futures = {pool.submit(worker.run, requirements): name for name, worker in workers.items()}
            for future in as_completed(futures):
                name = futures[future]
                reports[name] = future.result()
                after_each(name, reports[name])
        return {name: reports[name] for name in workers}

    @staticmethod
    def _fill_plan(
        choices: Any,
        requirements: Dict[str, Any],
        worker_outputs: Dict[str, Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Turn the LLM's choices into a full itinerary using the workers' real data.

        Args:
            choices: LLM output with flight_id, hotel_name, daily_plan, tradeoffs, and assumptions.
            requirements: Structured travel requirements.
            worker_outputs: Outputs from specialist workers.

        Returns:
            Itinerary with the selected flight and hotel, daily plan, and budget.
        """
        choices = choices if isinstance(choices, dict) else {}

        def pick(worker: str, key: str, chosen: Any) -> Dict[str, Any] | None:
            report = worker_outputs[worker]
            options = report.get("options") or []
            return next((item for item in options if item.get(key) == chosen), report.get("recommendation"))

        flight = pick("flight", "flight_id", choices.get("flight_id"))
        hotel = pick("hotel", "name", choices.get("hotel_name"))
        places = {place["name"]: place for place in worker_outputs["activities"].get("options") or []}

        daily_plan = []
        used = set()
        days = choices.get("daily_plan")
        for number, day in enumerate(days if isinstance(days, list) else [], start=1):
            day = day if isinstance(day, dict) else {}
            activities = []
            for item in day.get("activities") or []:
                name = item.get("name") if isinstance(item, dict) else item
                if name not in places or name in used:  # Skip invented or repeated places.
                    continue
                used.add(name)
                activities.append({
                    "name": name,
                    "time": item.get("time") if isinstance(item, dict) else None,
                    "area": places[name].get("area"),
                    "notes": places[name].get("notes"),
                })
            daily_plan.append({"day": number, "date": day.get("date"), "activities": activities})

        travellers = max(int(requirements.get("traveller_count") or 1), 1)
        flight_cost = (flight.get("total_price_inr") or flight["price_inr"] * travellers) if flight else None
        hotel_cost = hotel.get("total_price_inr") if hotel else None
        return {
            "selected_flight": flight,
            "selected_hotel": hotel,
            "daily_plan": daily_plan,
            "budget": {
                "flights_inr": flight_cost,
                "hotel_inr": hotel_cost,
                "activities_inr": "not included, prices unknown",
                "estimated_total_inr": (flight_cost or 0) + (hotel_cost or 0),
            },
            "tradeoffs": choices.get("tradeoffs") or [],
            "assumptions": choices.get("assumptions") or [],
        }

    def create_draft_itinerary(
        self,
        requirements: Dict[str, Any],
        worker_outputs: Dict[str, Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Create the first itinerary draft from worker outputs.

        Args:
            requirements: Structured travel requirements.
            worker_outputs: Outputs from specialist workers.

        Returns:
            Draft itinerary.
        """
        if self.llm.demo_mode == "live":
            system_prompt = (
                "You are the synthesis manager in a travel-planning team. "
                "Create a first-draft itinerary using only the worker outputs. "
                "Return JSON with keys: flight_id, hotel_name, daily_plan, tradeoffs, assumptions. "
                "Keep the plan practical and day-wise."
                + GROUNDING_RULES
                + PLAN_FORMAT
            )
            choices = self.llm.complete_json(
                system_prompt,
                {"requirements": requirements, "worker_outputs": compact_reports(worker_outputs)},
                purpose="initial itinerary synthesis",
            )
            return self._fill_plan(choices, requirements, worker_outputs)

        flight = worker_outputs["flight"].get("recommendation")
        hotel = worker_outputs["hotel"].get("recommendation")
        activities = worker_outputs["activities"].get("recommendation") or []
        if not flight or not hotel:
            return {
                "status": "blocked",
                "reason": "Missing flight or hotel recommendation.",
                "worker_outputs": worker_outputs,
            }

        duration_days = int(requirements.get("duration_days") or 4)
        traveller_count = int(requirements.get("traveller_count") or 1)
        # Keep the itinerary grounded and non-repetitive: every listed activity should
        # come from the worker recommendation and appear at most once in the day plan.
        selected_activities = activities[: min(len(activities), max(duration_days + 1, 3))]
        activity_queue = list(selected_activities)

        daily_plan = []
        planned_activities: List[Dict[str, Any]] = []
        for day in range(1, duration_days + 1):
            if day == 1:
                max_activities = 1
                focus = "Arrival and light local exploration"
            elif day == duration_days:
                max_activities = 1 if activity_queue else 0
                focus = "Slow morning and departure buffer"
            else:
                # Reserve one lighter option for the final day when possible.
                remaining_middle_days = max(duration_days - day, 0)
                reserve_for_departure = 1 if remaining_middle_days == 1 and len(activity_queue) > 2 else 0
                max_activities = min(2, max(len(activity_queue) - reserve_for_departure, 0))
                focus = "Preference-led sightseeing block"

            day_activities = []
            for _ in range(max_activities):
                if activity_queue:
                    activity = activity_queue.pop(0)
                    day_activities.append(activity)
                    planned_activities.append(activity)

            daily_plan.append({
                "day": day,
                "focus": focus,
                "activities": [
                    {
                        "name": activity.get("name"),
                        "area": activity.get("area"),
                        "best_time": activity.get("best_time"),
                        "duration_hours": activity.get("duration_hours"),
                        "estimated_cost_inr": activity.get("cost_inr"),
                        "why_it_fits": activity.get("notes"),
                    }
                    for activity in day_activities
                ],
            })

        budget = estimate_trip_budget(flight, hotel, planned_activities, traveller_count)

        return {
            "status": "draft",
            "selected_flight": flight,
            "selected_hotel": hotel,
            "daily_plan": daily_plan,
            "budget": budget,
            "tradeoffs": [
                "Uses local sample data rather than live inventory.",
                "Prioritises avoiding red-eye flights when requested.",
                "Keeps hotel selection close to the stated budget before premium views.",
            ],
            "assumptions": requirements.get("assumptions", []),
        }

    def refine_itinerary(
        self,
        requirements: Dict[str, Any],
        draft_itinerary: Dict[str, Any],
        critique: Dict[str, Any],
        worker_outputs: Dict[str, Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Apply critic feedback and produce a final itinerary.

        Args:
            requirements: Structured travel requirements.
            draft_itinerary: Initial itinerary.
            critique: Reflexion critique.
            worker_outputs: Worker outputs.

        Returns:
            Refined final itinerary.
        """
        if self.llm.demo_mode == "live":
            system_prompt = (
                "You are the final manager agent. Refine the itinerary using critic feedback. "
                "Return JSON with keys: final_itinerary, changes_after_critique, final_notes. "
                "Keep recommendations grounded in the worker outputs. "
                "final_itinerary has the keys flight_id, hotel_name, daily_plan, tradeoffs, assumptions. "
                "changes_after_critique and final_notes are lists of at most 3 short sentences."
                + GROUNDING_RULES
                + PLAN_FORMAT
            )
            final_output = self.llm.complete_json(
                system_prompt,
                {
                    "requirements": requirements,
                    "draft_itinerary": draft_itinerary,
                    "critique": critique,
                    "worker_outputs": compact_reports(worker_outputs),
                },
                purpose="final itinerary refinement",
            )
            final_output["final_itinerary"] = self._fill_plan(
                final_output.get("final_itinerary"), requirements, worker_outputs
            )
            # Added in code so the LLM cannot drop or contradict a worker's warning.
            final_output["warnings"] = [
                report["warning"] for report in worker_outputs.values() if report.get("warning")
            ]
            return final_output

        refined = dict(draft_itinerary)
        changes = []
        hotel_budget = int(requirements.get("hotel_budget_inr") or 0)
        hotel_options = worker_outputs["hotel"].get("options", [])
        current_hotel = refined.get("selected_hotel", {})

        if hotel_budget and int(current_hotel.get("total_price_inr", 0)) > hotel_budget:
            cheaper_options = [hotel for hotel in hotel_options if int(hotel.get("total_price_inr", 0)) <= hotel_budget]
            if cheaper_options:
                refined["selected_hotel"] = cheaper_options[0]
                changes.append(f"Changed hotel to {cheaper_options[0]['name']} to respect the stated hotel budget.")

        if not changes:
            changes.append("Kept core choices and made assumptions/trade-offs explicit.")

        refined["status"] = "final"
        refined["quality_score_after_reflexion"] = critique.get("quality_score")
        refined["critic_summary"] = critique.get("overall_assessment")
        return {
            "final_itinerary": refined,
            "changes_after_critique": changes,
            "final_notes": [
                "This is a teaching demo using sample data, not a booking engine.",
                "In production, each local tool can be replaced by a live API adapter.",
                "The same project can later be refactored with deeper agent frameworks.",
            ],
        }

    def run(
        self,
        user_request: str,
        should_stop: Callable[[], bool] | None = None,
        on_step: StepCallback | None = None,
    ) -> Dict[str, Any]:
        """Run the complete manager-worker-reflexion pipeline.

        Args:
            user_request: Natural-language trip request.
            should_stop: Optional check made before each step. If it returns True, planning stops.
            on_step: Optional callback for live progress.

        Returns:
            Full state trace for the run.

        Raises:
            PlanningCancelled: If should_stop returned True.
        """
        def tell(agent: str, kind: str, text: str) -> None:
            if on_step:
                on_step(agent, kind, text)

        def begin(agent: str, text: str) -> None:
            if should_stop and should_stop():
                raise PlanningCancelled()
            tell(agent, "start", text)

        def report_worker(name: str, report: Dict[str, Any]) -> None:
            tell(name, "result", f"{len(report.get('options') or [])} options found")
            trace = report.get("react_trace")
            for line in trace if isinstance(trace, list) else []:
                tell(name, "trace", str(line))
            if report.get("warning"):
                tell(name, "warning", report["warning"])

        begin("manager", "reading your request")
        requirements = self.parse_request(user_request)
        tell("manager", "result", f"{requirements.get('origin')} to {requirements.get('destination')}, "
                                  f"{requirements.get('duration_days')} days")
        searches = {"flight": "searching flights", "hotel": "searching hotels", "activities": "searching places to visit"}
        worker_outputs = self.run_workers(requirements, lambda name: begin(name, searches[name]), report_worker)

        begin("manager", "writing the first draft")
        draft_itinerary = self.create_draft_itinerary(requirements, worker_outputs)
        tell("manager", "result", "draft ready")

        begin("critic", "checking the draft")
        critique = self.critic.evaluate(requirements, draft_itinerary, worker_outputs)
        tell("critic", "result", "review sent to the manager")

        begin("manager", "improving the plan")
        final_output = self.refine_itinerary(requirements, draft_itinerary, critique, worker_outputs)
        tell("manager", "result", "plan ready")

        return {
            "user_request": user_request,
            "requirements": requirements,
            "worker_outputs": worker_outputs,
            "draft_itinerary": draft_itinerary,
            "critique": critique,
            "final_output": final_output,
        }
