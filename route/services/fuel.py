"""
fuel.py — Optimal fuel stop algorithm.

Implements a cost-minimizing greedy algorithm for the "gas station problem":
given a route with known distances, find which stations to stop at and how
many gallons to purchase at each stop to minimize total fuel cost while
ensuring the vehicle never runs out of fuel (max range = 500 miles).

Algorithm overview (Greedy with look-ahead):
─────────────────────────────────────────────
At each decision point (current position with some fuel remaining):
  1. Identify all reachable stations within current fuel range.
  2. If NO reachable stations before destination → we can reach destination directly.
  3. Find the CHEAPEST station reachable from our current position.
  4. Determine if the current station IS cheaper than all stations ahead within range:
     a. If YES → fill up completely (it won't get cheaper in range).
     b. If NO  → fill up just enough to reach the cheapest station ahead.
  5. Advance to the chosen station, deduct fuel used.
  6. Repeat until destination is reached.

This approach produces near-optimal solutions in O(n²) time where n is the
number of stations near the route — fast enough for real-time API responses.
"""

import logging
from typing import Any, Dict, List, Optional, Tuple

from .geo import (
    compute_cumulative_distances,
    find_stations_near_route,
    get_distance_along_route,
    haversine_distance,
)

logger = logging.getLogger(__name__)

# Vehicle constants (defaults; callers can override via arguments)
TANK_CAPACITY_MILES = 500.0   # Maximum range on a full tank
MILES_PER_GALLON = 10.0       # Fuel efficiency


def plan_fuel_stops(
    route_coordinates: List[Tuple[float, float]],
    stations: List[Dict[str, Any]],
    max_range_miles: float = TANK_CAPACITY_MILES,
    mpg: float = MILES_PER_GALLON,
    search_radius_miles: float = 30.0,
) -> Dict[str, Any]:
    """
    Plan optimal fuel stops along a route.

    Args:
        route_coordinates: Ordered list of (lat, lon) tuples from ORS.
        stations: List of fuel station dicts (from FuelStation.to_dict()).
        max_range_miles: Maximum vehicle range on a full tank (default 500).
        mpg: Vehicle fuel efficiency in miles per gallon (default 10).
        search_radius_miles: Max distance off-route to consider a station.

    Returns:
        Dict with:
          - stops: List of fuel stop dicts (ordered by position on route)
          - total_gallons: Total gallons purchased
          - total_cost: Total USD spent on fuel
          - avg_price_per_gallon: Weighted average price paid
    """
    if not route_coordinates:
        return _empty_result()

    total_distance = _route_distance(route_coordinates)
    logger.info("Planning fuel stops for %.1f mile route", total_distance)

    # ── Pre-process: find stations near the route & compute route distances ───
    stations_near_route = find_stations_near_route(
        route_coordinates, stations, max_distance_miles=search_radius_miles
    )
    logger.info(
        "Found %d stations within %.0f miles of route",
        len(stations_near_route), search_radius_miles,
    )

    if not stations_near_route:
        logger.warning("No fuel stations found near route!")
        return _empty_result(warning="No fuel stations found near this route.")

    cumulative_distances = compute_cumulative_distances(route_coordinates)

    # Attach distance_along_route to each station
    for station in stations_near_route:
        idx = station["closest_route_index"]
        station["distance_along_route"] = get_distance_along_route(idx, cumulative_distances)

    # Sort stations by position along the route
    stations_near_route.sort(key=lambda s: s["distance_along_route"])

    # ── Run greedy fuel stop algorithm ────────────────────────────────────────
    stops = _greedy_fuel_plan(
        stations_along_route=stations_near_route,
        total_distance_miles=total_distance,
        max_range_miles=max_range_miles,
        mpg=mpg,
    )

    # ── Compute summary statistics ────────────────────────────────────────────
    total_gallons = sum(s["gallons_added"] for s in stops)
    total_cost = sum(s["cost_at_stop"] for s in stops)
    avg_price = total_cost / total_gallons if total_gallons > 0 else 0.0

    logger.info(
        "Planned %d fuel stops: %.1f gallons, $%.2f total",
        len(stops), total_gallons, total_cost,
    )

    return {
        "stops": stops,
        "total_gallons": round(total_gallons, 3),
        "total_cost": round(total_cost, 2),
        "avg_price_per_gallon": round(avg_price, 3),
    }


def _greedy_fuel_plan(
    stations_along_route: List[Dict[str, Any]],
    total_distance_miles: float,
    max_range_miles: float,
    mpg: float,
) -> List[Dict[str, Any]]:
    """
    Core greedy algorithm.  Returns a list of stop dicts.

    The vehicle starts at position 0 with a full tank (max_range_miles of fuel).
    Fuel is tracked in "miles of range" units internally, then converted to
    gallons in the output using the provided mpg value.
    """
    current_position = 0.0                   # Miles from start
    current_fuel_miles = max_range_miles     # Start with a full tank
    stop_number = 0
    stops: List[Dict[str, Any]] = []

    # Work on a copy so we can progressively discard passed stations
    remaining_stations = list(stations_along_route)

    while current_position < total_distance_miles:
        miles_to_destination = total_distance_miles - current_position

        # If we have enough fuel to reach the destination → done
        if current_fuel_miles >= miles_to_destination:
            logger.debug(
                "Position %.1f: %.1f mi fuel remaining, destination %.1f mi away → done",
                current_position, current_fuel_miles, miles_to_destination,
            )
            break

        # Find stations reachable from current position with current fuel
        reachable = [
            s for s in remaining_stations
            if s["distance_along_route"] > current_position
            and (s["distance_along_route"] - current_position) <= current_fuel_miles
        ]

        if not reachable:
            # No stations reachable — route may be under-served with stations
            logger.warning(
                "No reachable stations from position %.1f with %.1f miles of fuel. "
                "Route may require stations closer together.",
                current_position, current_fuel_miles,
            )
            break

        # ── Decision: which station to stop at and how much to fill ──────────
        chosen_station, gallons_to_add = _choose_stop(
            reachable=reachable,
            remaining_stations=remaining_stations,
            current_position=current_position,
            current_fuel_miles=current_fuel_miles,
            total_distance_miles=total_distance_miles,
            max_range_miles=max_range_miles,
            mpg=mpg,
        )

        # ── Travel to chosen station ──────────────────────────────────────────
        distance_to_station = chosen_station["distance_along_route"] - current_position
        current_fuel_miles -= distance_to_station   # Consume fuel for the leg
        current_position = chosen_station["distance_along_route"]

        # ── Add fuel (capped so tank doesn't overflow) ────────────────────────
        # Convert remaining fuel-miles to gallons, cap to what the tank can hold
        max_gallons_to_add = (max_range_miles - current_fuel_miles) / mpg
        gallons_added = round(min(gallons_to_add, max_gallons_to_add), 3)

        fuel_miles_added = gallons_added * mpg
        current_fuel_miles += fuel_miles_added

        price = chosen_station["price_per_gallon"]
        cost = round(gallons_added * price, 2)

        stop_number += 1
        stop = {
            "stop_number": stop_number,
            "station_name": chosen_station["name"],
            "address": chosen_station.get("address", ""),
            "city": chosen_station["city"],
            "state": chosen_station["state"],
            "latitude": chosen_station["latitude"],
            "longitude": chosen_station["longitude"],
            "fuel_type": chosen_station.get("fuel_type", "Regular"),
            "price_per_gallon": round(price, 3),
            "gallons_added": gallons_added,
            "cost_at_stop": cost,
            "distance_from_start_miles": round(current_position, 2),
            "fuel_remaining_miles_after": round(current_fuel_miles, 1),
        }
        stops.append(stop)

        # Remove stations we've passed (including the current one)
        remaining_stations = [
            s for s in remaining_stations
            if s["distance_along_route"] > current_position
        ]

    return stops


def _choose_stop(
    reachable: List[Dict[str, Any]],
    remaining_stations: List[Dict[str, Any]],
    current_position: float,
    current_fuel_miles: float,
    total_distance_miles: float,
    max_range_miles: float,
    mpg: float,
) -> Tuple[Dict[str, Any], float]:
    """
    Choose which reachable station to stop at and how many gallons to buy.

    Strategy:
      1. Find the cheapest station within current reach.
      2. Look ahead from THAT station for even cheaper stations within max_range_miles.
      3. If a cheaper station exists ahead of the cheapest reachable station →
         stop at cheapest reachable, buy only enough to reach the cheaper one.
      4. Otherwise → fill up completely at the cheapest reachable station.

    Returns:
        (chosen_station_dict, gallons_to_add)
    """
    # Find cheapest among immediately reachable stations
    cheapest_reachable = min(reachable, key=lambda s: s["price_per_gallon"])

    # Look ahead: stations reachable FROM cheapest_reachable within max_range
    ahead_from_cheapest = [
        s for s in remaining_stations
        if s["distance_along_route"] > cheapest_reachable["distance_along_route"]
        and (s["distance_along_route"] - cheapest_reachable["distance_along_route"]) <= max_range_miles
    ]

    # Is there a cheaper option ahead?
    cheaper_ahead = [
        s for s in ahead_from_cheapest
        if s["price_per_gallon"] < cheapest_reachable["price_per_gallon"]
    ]

    if cheaper_ahead:
        # Don't fill up fully — buy just enough fuel to reach the cheapest ahead
        target = min(cheaper_ahead, key=lambda s: s["price_per_gallon"])
        miles_needed_to_target = target["distance_along_route"] - current_position
        fuel_miles_needed = miles_needed_to_target - current_fuel_miles

        if fuel_miles_needed > 0:
            gallons = fuel_miles_needed / mpg
        else:
            # We already have enough fuel to reach the cheaper station; take
            # a minimal top-up to ensure we don't run dry unexpectedly.
            gallons = 0.1
    else:
        # Cheapest reachable is the best option in range — fill up completely
        miles_to_station = cheapest_reachable["distance_along_route"] - current_position
        remaining_fuel_on_arrival = current_fuel_miles - miles_to_station
        miles_to_fill = max_range_miles - remaining_fuel_on_arrival
        gallons = miles_to_fill / mpg

    gallons = max(0.1, gallons)  # Always add at least a tiny amount
    return cheapest_reachable, gallons


def _route_distance(route_coordinates: List[Tuple[float, float]]) -> float:
    """Calculate total route distance in miles from coordinate list."""
    total = 0.0
    for i in range(1, len(route_coordinates)):
        prev = route_coordinates[i - 1]
        curr = route_coordinates[i]
        total += haversine_distance(prev[0], prev[1], curr[0], curr[1])
    return total


def _empty_result(warning: Optional[str] = None) -> Dict[str, Any]:
    """Return an empty fuel plan result dict."""
    result: Dict[str, Any] = {
        "stops": [],
        "total_gallons": 0.0,
        "total_cost": 0.0,
        "avg_price_per_gallon": 0.0,
    }
    if warning:
        result["warning"] = warning
    return result
