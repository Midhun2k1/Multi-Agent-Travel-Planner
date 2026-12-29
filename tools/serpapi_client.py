"""Shared SerpApi client for the live flight, hotel, and activity searches.

The free plan allows 250 searches per month across all three. Repeating an identical
search within an hour is served free from SerpApi's cache.
"""

from __future__ import annotations

import os
from typing import Any, Dict

import requests

SERPAPI_URL = "https://serpapi.com/search.json"
REQUEST_TIMEOUT_SECONDS = 60


class LiveSearchError(RuntimeError):
    """A live search could not be completed (different from finding no results)."""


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
