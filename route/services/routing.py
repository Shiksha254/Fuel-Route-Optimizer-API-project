"""
routing.py — OpenRouteService (ORS) integration.

Handles all external API calls to ORS.  The design minimises API calls:
  - ONE call to /v2/directions for the full route (with geometry)
  - Geocoding of start/end is done via ORS /geocode/search (max 2 calls)
    before the directions call, giving a total of 1–3 API calls maximum.

Results are cached in Django's cache framework to avoid repeat calls
for the same origin/destination pair.
"""

import hashlib
import logging
from typing import Any, Dict, List, Tuple

import requests
from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)

# ── Constants ──────────────────────────────────────────────────────────────────
ORS_BASE_URL = "https://api.openrouteservice.org"
DIRECTIONS_URL = f"{ORS_BASE_URL}/v2/directions/driving-car/geojson"
GEOCODE_URL = f"{ORS_BASE_URL}/geocode/search"
CACHE_TTL = 3600  # 1 hour
REQUEST_TIMEOUT = 30  # seconds


class ORSError(Exception):
    """Raised when OpenRouteService returns an error."""


def _get_api_key() -> str:
    """Return the ORS API key from settings, raising clearly if missing."""
    key = getattr(settings, "ORS_API_KEY", "")
    if not key:
        raise ORSError(
            "ORS_API_KEY is not set. Please add it to your .env file. "
            "Get a free key at https://openrouteservice.org/dev/#/login"
        )
    return key


def _cache_key(prefix: str, *parts: str) -> str:
    """Build a deterministic cache key."""
    raw = f"{prefix}:" + "|".join(p.lower().strip() for p in parts)
    return hashlib.md5(raw.encode()).hexdigest()


def geocode_location(location_str: str) -> Tuple[float, float]:
    """
    Convert a location string (e.g. "New York, NY") to (latitude, longitude).

    Results are cached for 1 hour to avoid repeat API calls.

    Args:
        location_str: Human-readable US location string.

    Returns:
        Tuple of (latitude, longitude).

    Raises:
        ORSError: If geocoding fails or no results found.
    """
    cache_key = _cache_key("geocode", location_str)
    cached = cache.get(cache_key)
    if cached:
        logger.debug("Geocode cache hit for '%s'", location_str)
        return cached

    api_key = _get_api_key()
    params: Dict[str, Any] = {
        "api_key": api_key,
        "text": location_str,
        "boundary.country": "US",
        "size": 1,
    }

    try:
        response = requests.get(GEOCODE_URL, params=params, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
    except requests.exceptions.Timeout:
        raise ORSError(f"Geocoding request timed out for '{location_str}'")
    except requests.exceptions.RequestException as e:
        raise ORSError(f"Geocoding request failed for '{location_str}': {e}")

    data = response.json()
    features = data.get("features", [])
    if not features:
        raise ORSError(
            f"Could not geocode location: '{location_str}'. "
            "Please provide a more specific US city/address."
        )

    # ORS returns coordinates as [longitude, latitude]
    lon, lat = features[0]["geometry"]["coordinates"]
    result = (lat, lon)
    cache.set(cache_key, result, CACHE_TTL)
    logger.info("Geocoded '%s' → lat=%.5f, lon=%.5f", location_str, lat, lon)
    return result


def get_route(
    start_location: str,
    end_location: str,
) -> Dict[str, Any]:
    """
    Fetch the full driving route between two US locations from ORS.

    API call strategy (minimises external calls):
      1. Check cache → return immediately if hit (0 external calls)
      2. Geocode start and end (up to 2 ORS calls, cached individually)
      3. Call /v2/directions with full geometry (1 ORS call)
      Total: 1–3 ORS calls on a cold cache, 0 on a warm cache.

    Args:
        start_location: Start location string (e.g. "Chicago, IL")
        end_location: End location string (e.g. "Houston, TX")

    Returns:
        Dict containing route geometry, distance, duration, and bounding box.

    Raises:
        ORSError: If the API call fails or returns an error.
    """
    route_cache_key = _cache_key("route", start_location, end_location)
    cached_route = cache.get(route_cache_key)
    if cached_route:
        logger.info("Route cache hit for '%s' → '%s'", start_location, end_location)
        return cached_route

    api_key = _get_api_key()

    logger.info("Geocoding start: '%s'", start_location)
    start_lat, start_lon = geocode_location(start_location)

    logger.info("Geocoding end: '%s'", end_location)
    end_lat, end_lon = geocode_location(end_location)

    # ORS expects coordinates as [longitude, latitude]
    payload: Dict[str, Any] = {
        "coordinates": [
            [start_lon, start_lat],
            [end_lon, end_lat],
        ],
        "instructions": False,
        "geometry_simplify": False,
        "elevation": False,
    }

    headers = {
        "Authorization": api_key,
        "Content-Type": "application/json",
        "Accept": "application/json, application/geo+json",
    }

    logger.info(
        "Calling ORS /v2/directions from (%.5f,%.5f) to (%.5f,%.5f)",
        start_lat, start_lon, end_lat, end_lon,
    )

    response = None
    try:
        response = requests.post(
            DIRECTIONS_URL,
            json=payload,
            headers=headers,
            timeout=REQUEST_TIMEOUT,
        )
        response.raise_for_status()
    except requests.exceptions.Timeout:
        raise ORSError("ORS directions request timed out. Please try again.")
    except requests.exceptions.HTTPError as e:
        if response is not None:
            _handle_ors_http_error(response, e)
        else:
            raise ORSError(f"ORS directions request failed: {e}")
    except requests.exceptions.RequestException as e:
        raise ORSError(f"ORS directions request failed: {e}")

    data = response.json()

    try:
        feature = data["features"][0]
        geometry = feature["geometry"]
        summary = feature["properties"]["summary"]

        raw_coords = geometry["coordinates"]
        route_coordinates: List[Tuple[float, float]] = [
            (coord[1], coord[0]) for coord in raw_coords
        ]

        distance_meters = summary["distance"]
        distance_miles = distance_meters / 1609.344
        duration_seconds = summary["duration"]
        duration_hours = duration_seconds / 3600

        bbox = data.get("bbox", [])

    except (KeyError, IndexError) as e:
        raise ORSError(f"Unexpected ORS response format: {e}. Response: {data}")

    result = {
        "geometry": geometry,
        "route_coordinates": route_coordinates,
        "distance_meters": distance_meters,
        "distance_miles": round(distance_miles, 2),
        "duration_seconds": duration_seconds,
        "duration_hours": round(duration_hours, 2),
        "start_coords": (start_lat, start_lon),
        "end_coords": (end_lat, end_lon),
        "bbox": bbox,
    }

    cache.set(route_cache_key, result, CACHE_TTL)
    logger.info(
        "Route fetched: %.1f miles, %.1f hours. Geometry points: %d",
        distance_miles, duration_hours, len(route_coordinates),
    )
    return result


def _handle_ors_http_error(response: requests.Response, exc: Exception) -> None:
    """Parse ORS error responses and raise a meaningful ORSError."""
    try:
        error_data = response.json()
        error_msg = (
            error_data.get("error", {}).get("message")
            or error_data.get("message")
            or str(exc)
        )
    except ValueError:
        error_msg = str(exc)

    if response.status_code == 403:
        raise ORSError(
            f"ORS API key is invalid or missing permissions. "
            f"Please check your ORS_API_KEY in .env. Details: {error_msg}"
        )
    elif response.status_code == 429:
        raise ORSError(
            "ORS rate limit exceeded. Please wait a moment and try again."
        )
    elif response.status_code == 404:
        raise ORSError(
            f"ORS could not find a route between these locations. Details: {error_msg}"
        )
    else:
        raise ORSError(f"ORS API error ({response.status_code}): {error_msg}")

