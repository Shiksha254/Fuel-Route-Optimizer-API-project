"""
geo.py — Geospatial utility functions.

Provides haversine distance calculations and fast spatial filtering
of fuel stations near a route geometry.  All computations run locally
with no external API calls.
"""

import math
from typing import List, Tuple, Dict, Any


EARTH_RADIUS_MILES = 3958.8


def haversine_distance(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """
    Calculate the great-circle distance between two points on Earth.

    Uses the Haversine formula which is accurate for distances up to a few
    thousand miles.

    Args:
        lat1, lon1: Coordinates of point 1 (degrees)
        lat2, lon2: Coordinates of point 2 (degrees)

    Returns:
        Distance in miles.
    """
    lat1_r = math.radians(lat1)
    lat2_r = math.radians(lat2)
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)

    a = math.sin(dlat / 2) ** 2 + math.cos(lat1_r) * math.cos(lat2_r) * math.sin(dlon / 2) ** 2
    c = 2 * math.asin(math.sqrt(a))
    return EARTH_RADIUS_MILES * c


def point_to_segment_distance(
    px: float, py: float,
    ax: float, ay: float,
    bx: float, by: float,
) -> float:
    """
    Compute the minimum distance (in degrees, approximate) from point P
    to line segment AB. Used for fast pre-filtering of stations near the route.
    """
    dx = bx - ax
    dy = by - ay
    if dx == 0 and dy == 0:
        return math.sqrt((px - ax) ** 2 + (py - ay) ** 2)

    t = ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)
    t = max(0.0, min(1.0, t))
    nearest_x = ax + t * dx
    nearest_y = ay + t * dy
    return math.sqrt((px - nearest_x) ** 2 + (py - nearest_y) ** 2)


def find_stations_near_route(
    route_coordinates: List[Tuple[float, float]],
    stations: List[Dict[str, Any]],
    max_distance_miles: float = 30.0,
    sample_interval: int = 5,
) -> List[Dict[str, Any]]:
    """
    Filter stations that lie within `max_distance_miles` of any point on the route.

    Strategy (fast two-pass approach):
      Pass 1 — Use bounding-box pre-filter to eliminate stations far from route area.
      Pass 2 — Haversine check against sampled route points for remaining candidates.

    Args:
        route_coordinates: List of (lat, lon) tuples from ORS geometry.
        stations: List of station dicts with 'latitude' and 'longitude' keys.
        max_distance_miles: Maximum distance from route to include a station.
        sample_interval: Check every Nth route point to speed up computation.

    Returns:
        Filtered list of station dicts, each enriched with 'closest_route_index'
        and 'distance_from_route_miles'.
    """
    if not route_coordinates or not stations:
        return []

    # ── Pass 1: Bounding box filter ──────────────────────────────────────────
    lats = [p[0] for p in route_coordinates]
    lons = [p[1] for p in route_coordinates]
    # Add a degree of padding (~69 miles lat, ~55-69 miles lon)
    padding = max_distance_miles / 55.0
    min_lat = min(lats) - padding
    max_lat = max(lats) + padding
    min_lon = min(lons) - padding
    max_lon = max(lons) + padding

    bbox_candidates = [
        s for s in stations
        if min_lat <= s["latitude"] <= max_lat and min_lon <= s["longitude"] <= max_lon
    ]

    if not bbox_candidates:
        return []

    # ── Pass 2: Precise haversine distance check ─────────────────────────────
    sampled_points = route_coordinates[::sample_interval]
    # Always include last point
    if route_coordinates[-1] not in sampled_points:
        sampled_points.append(route_coordinates[-1])

    near_route: List[Dict[str, Any]] = []
    for station in bbox_candidates:
        s_lat = station["latitude"]
        s_lon = station["longitude"]
        min_dist = float("inf")
        closest_idx = 0

        for idx, (r_lat, r_lon) in enumerate(sampled_points):
            dist = haversine_distance(s_lat, s_lon, r_lat, r_lon)
            if dist < min_dist:
                min_dist = dist
                closest_idx = idx * sample_interval

        if min_dist <= max_distance_miles:
            enriched = station.copy()
            enriched["distance_from_route_miles"] = round(min_dist, 2)
            enriched["closest_route_index"] = min(closest_idx, len(route_coordinates) - 1)
            near_route.append(enriched)

    return near_route


def compute_cumulative_distances(
    route_coordinates: List[Tuple[float, float]],
) -> List[float]:
    """
    Compute cumulative distance (miles) at each route point from the start.

    Args:
        route_coordinates: List of (lat, lon) tuples.

    Returns:
        List of cumulative distances (same length as route_coordinates).
        First element is always 0.0.
    """
    cumulative = [0.0]
    for i in range(1, len(route_coordinates)):
        prev_lat, prev_lon = route_coordinates[i - 1]
        curr_lat, curr_lon = route_coordinates[i]
        seg_dist = haversine_distance(prev_lat, prev_lon, curr_lat, curr_lon)
        cumulative.append(cumulative[-1] + seg_dist)
    return cumulative


def get_distance_along_route(
    station_route_index: int,
    cumulative_distances: List[float],
) -> float:
    """
    Return the cumulative distance (miles from start) at a given route index.
    """
    if station_route_index >= len(cumulative_distances):
        return cumulative_distances[-1]
    return cumulative_distances[station_route_index]
