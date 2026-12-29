"""Command-line runner for the multi-agent travel planner sprint."""

from __future__ import annotations

import argparse
import os
from typing import Any, Callable, Dict

from agents.manager import StepCallback, TravelPlannerManager
from utils import LLMClient, load_project_env, pretty_json


DEFAULT_REQUEST = (
    "Plan a 4-day trip from Mumbai to Singapore for two people. Keep it mid-budget, "
    "avoid red-eye flights, prefer food, city views, and cultural sites. "
    "Keep the total hotel budget under ₹45,000."
)


def build_parser() -> argparse.ArgumentParser:
    """Create the command-line argument parser.

    Returns:
        Configured argparse parser.
    """
    parser = argparse.ArgumentParser(description="Run the multi-agent travel planner demo.")
    parser.add_argument("--request", default=DEFAULT_REQUEST, help="Natural-language travel request.")
    parser.add_argument(
        "--demo-mode",
        choices=["offline", "live"],
        default=None,
        help="offline uses deterministic logic; live uses OpenAI calls.",
    )
    parser.add_argument("--show-trace", action="store_true", help="Print the full state trace.")
    return parser


def run_pipeline(
    user_request: str,
    demo_mode: str | None = None,
    should_stop: Callable[[], bool] | None = None,
    on_step: StepCallback | None = None,
) -> Dict[str, Any]:
    """Run the travel-planner pipeline.

    Args:
        user_request: Natural-language request.
        demo_mode: Optional override for DEMO_MODE.
        should_stop: Optional check that stops planning early when it returns True.
        on_step: Optional callback for live progress.

    Returns:
        Full pipeline result.
    """
    settings = load_project_env()
    if demo_mode:
        os.environ["DEMO_MODE"] = demo_mode
        settings["demo_mode"] = demo_mode

    try:
        temperature = float(settings["temperature"])
    except ValueError:
        temperature = 0.2

    llm = LLMClient(
        demo_mode=settings["demo_mode"],
        model_name=settings["model_name"],
        temperature=temperature,
    )
    manager = TravelPlannerManager(llm=llm)
    return manager.run(user_request, should_stop, on_step)


def main() -> None:
    """Run the command-line demo."""
    parser = build_parser()
    args = parser.parse_args()
    result = run_pipeline(args.request, args.demo_mode)

    print("\n=== Final Travel Plan ===")
    print(pretty_json(result["final_output"]))

    if args.show_trace:
        print("\n=== Full Manager-Worker Trace ===")
        print(pretty_json(result))


if __name__ == "__main__":
    main()
