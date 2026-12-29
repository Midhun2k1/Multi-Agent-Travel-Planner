"""Utility helpers for the multi-agent travel planner sprint.

The package defaults to offline mode so the architecture can be demonstrated
without API credentials. Set DEMO_MODE=live and provide OPENAI_API_KEY for
live LLM calls.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, Optional

from dotenv import load_dotenv

try:
    from openai import OpenAI
except ImportError:  # pragma: no cover - handled with a clear runtime message
    OpenAI = None  # type: ignore

try:
    from langsmith.wrappers import wrap_openai
except ImportError:  # pragma: no cover - LangSmith is optional at runtime
    wrap_openai = None  # type: ignore


PROJECT_ROOT = Path(__file__).resolve().parent


def load_project_env() -> Dict[str, str]:
    """Load .env values and return the main runtime settings.

    Returns:
        Dictionary containing demo mode, model name, temperature, and tracing flags.
    """
    load_dotenv(PROJECT_ROOT / ".env")
    return {
        "demo_mode": os.getenv("DEMO_MODE", "live").strip().lower(),
        "model_name": os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip(),
        "temperature": os.getenv("OPENAI_TEMPERATURE", "0.2").strip(),
        "langsmith_tracing": os.getenv("LANGSMITH_TRACING", "false").strip().lower(),
    }


def load_json_file(path: Path) -> Any:
    """Read a JSON file from disk.

    Args:
        path: Absolute or relative path to a JSON file.

    Returns:
        Parsed JSON content.

    Raises:
        FileNotFoundError: If the file does not exist.
        ValueError: If the file contains invalid JSON.
    """
    if not path.exists():
        raise FileNotFoundError(f"Could not find data file: {path}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in {path.name}: {exc}") from exc


def parse_json_safely(raw_text: str, fallback: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Parse a JSON object from model output with a friendly fallback.

    Args:
        raw_text: Text expected to contain a JSON object.
        fallback: Value to return if parsing fails.

    Returns:
        Parsed dictionary, or fallback when provided.
    """
    try:
        parsed = json.loads(raw_text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    return fallback or {"error": "Model returned malformed JSON", "raw_text": raw_text}


def pretty_json(data: Any) -> str:
    """Format Python data as readable JSON text.

    Args:
        data: Any JSON-serialisable value.

    Returns:
        Pretty JSON string.
    """
    return json.dumps(data, indent=2, ensure_ascii=False)


# Fields the LLM does not need when planning. Leaving them out makes calls faster and cheaper.
_HIDDEN_FROM_LLM = {"search_url", "link", "source", "selection_score", "origin_airport", "destination_airport"}


def compact_reports(worker_outputs: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """Shorten worker reports before sending them to the LLM.

    Args:
        worker_outputs: Reports from the flight, hotel, and activity workers.

    Returns:
        The options without unneeded fields, plus the names of the recommended ones.
    """
    def name_of(option: Any) -> Any:
        return (option.get("flight_id") or option.get("name")) if isinstance(option, dict) else option

    compact = {}
    for worker, report in worker_outputs.items():
        chosen = report.get("recommendation")
        compact[worker] = {
            "options": [
                {key: value for key, value in option.items() if key not in _HIDDEN_FROM_LLM}
                for option in report.get("options") or []
            ],
            "recommended": [name_of(item) for item in chosen] if isinstance(chosen, list) else name_of(chosen),
            "rationale": report.get("rationale"),
            "warning": report.get("warning"),
        }
    return compact


class LLMClient:
    """Small wrapper around OpenAI JSON-mode calls with optional LangSmith tracing."""

    def __init__(self, demo_mode: str = "offline", model_name: str = "gpt-4o-mini", temperature: float = 0.2):
        """Create a client.

        Args:
            demo_mode: "offline" for deterministic classroom mode, "live" for OpenAI calls.
            model_name: OpenAI model name.
            temperature: Sampling temperature for live calls.
        """
        self.demo_mode = demo_mode
        self.model_name = model_name
        self.temperature = temperature
        self._client = None

        if self.demo_mode == "live":
            api_key = os.getenv("OPENAI_API_KEY")
            if not api_key:
                raise RuntimeError(
                    "OPENAI_API_KEY is missing. Add it to .env or set DEMO_MODE=offline "
                    "to run the classroom-safe deterministic version."
                )
            if OpenAI is None:
                raise RuntimeError("The openai package is not installed. Run: pip install -r requirements.txt")
            client = OpenAI(api_key=api_key)
            langsmith_enabled = os.getenv("LANGSMITH_TRACING", "false").lower() == "true"
            langsmith_key = os.getenv("LANGSMITH_API_KEY")
            if langsmith_enabled and langsmith_key and wrap_openai is not None:
                client = wrap_openai(client)
            self._client = client

    def complete_json(self, system_prompt: str, user_payload: Dict[str, Any], purpose: str) -> Dict[str, Any]:
        """Call the model and ask for a JSON object.

        Args:
            system_prompt: Instruction prompt for the agent.
            user_payload: JSON-serialisable payload passed to the model.
            purpose: Human-readable purpose shown in error messages.

        Returns:
            Parsed JSON object.

        Raises:
            RuntimeError: If live mode call fails.
        """
        if self.demo_mode != "live":
            raise RuntimeError("LLMClient.complete_json should only be called in live mode.")

        # COST NOTE: Each call is intentionally small. A full demo uses about 5-7 calls
        # with local data, usually well under the target classroom cost when using gpt-4o-mini.
        try:
            response = self._client.chat.completions.create(
                model=self.model_name,
                temperature=self.temperature,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": system_prompt},
                    {
                        "role": "user",
                        "content": json.dumps(user_payload, ensure_ascii=False, indent=2),
                    },
                ],
            )
        except Exception as exc:  # pragma: no cover - depends on live API/network
            raise RuntimeError(f"Live LLM call failed while handling {purpose}: {exc}") from exc

        content = response.choices[0].message.content or "{}"
        parsed = parse_json_safely(content)
        if "error" in parsed:
            parsed["purpose"] = purpose
        return parsed
