"""Shared SerpApi client for the live flight, hotel, and activity searches.

The free plan allows 250 searches per month across all three. Repeating an identical
search within an hour is served free from SerpApi's cache.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any, Dict

import requests

SERPAPI_URL = "https://serpapi.com/search.json"
REQUEST_TIMEOUT_SECONDS = 60
CACHE_DIR = Path(__file__).resolve().parent.parent / ".cache" / "serpapi"


class LiveSearchError(RuntimeError):
    """A live search could not be completed (different from finding no results)."""


def call_serpapi_cached(params: Dict[str, Any], max_age_days: int) -> Dict[str, Any]:
    """Like call_serpapi, but reuse a saved answer if it is recent enough.

    Use it only for data that rarely changes, such as tourist places, and never for prices.

    Args:
        params: Search parameters, including the engine name.
        max_age_days: How long a saved answer can be reused.

    Returns:
        Response JSON, or an empty dictionary if the search found nothing.
    """
    key = hashlib.sha256(json.dumps(params, sort_keys=True).encode()).hexdigest()
    path = CACHE_DIR / f"{key}.json"
    try:
        if time.time() - path.stat().st_mtime < max_age_days * 86400:
            return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass  # Not saved yet, or unreadable: search again.

    data = call_serpapi(params)
    if data:
        try:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data), encoding="utf-8")
        except OSError:
            pass  # Saving is only an optimisation.
    return data


def call_serpapi(params: Dict[str, Any]) -> Dict[str, Any]:
    """Call SerpApi and return its JSON.

    Error messages never include the request URL, because it contains the API key.

    Args:
        params: Search parameters, including the engine name.

    Returns:
        Response JSON, or an empty dictionary if the search found nothing.

    Raises:
        LiveSearchError: If the key is missing or the call fails.
    """
    api_key = os.getenv("SERPAPI_API_KEY", "").strip()
    if not api_key:
        raise LiveSearchError("SERPAPI_API_KEY is missing from .env")
    try:
        response = requests.get(
            SERPAPI_URL, params={**params, "api_key": api_key}, timeout=REQUEST_TIMEOUT_SECONDS
        )
    except requests.RequestException as exc:
        raise LiveSearchError(f"could not reach SerpApi ({type(exc).__name__})") from None

    try:
        data = response.json()
    except ValueError:
        raise LiveSearchError(f"SerpApi returned HTTP {response.status_code} without valid JSON") from None

    error = str(data.get("error") or "")
    if response.ok and "returned any results" in error:
        return {}
    if error or not response.ok:
        raise LiveSearchError(f"SerpApi HTTP {response.status_code}: {error or 'unknown error'}")
    return data
