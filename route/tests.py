"""
tests.py — Unit and integration tests for the Fuel Route Optimizer API.

Run with: python manage.py test route
"""

from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase
from rest_framework import status
from rest_framework.test import APITestCase

from .models import FuelStation
from .services.fuel import _greedy_fuel_plan
from .services.geo import (
    compute_cumulative_distances,
    find_stations_near_route,
    haversine_distance,
)
from .services.routing import ORSError


# ─────────────────────────────────────────────────────────────────────────────
# Geo Utility Tests
# ─────────────────────────────────────────────────────────────────────────────


class HaversineDistanceTests(TestCase):
    """Tests for the haversine distance calculation."""

    def test_same_point_is_zero(self):
        dist = haversine_distance(40.7128, -74.0060, 40.7128, -74.0060)
        self.assertAlmostEqual(dist, 0.0, places=5)

    def test_new_york_to_los_angeles(self):
        """NY to LA is approximately 2,451 miles (great-circle)."""
        dist = haversine_distance(40.7128, -74.0060, 34.0522, -118.2437)
        self.assertAlmostEqual(dist, 2451.0, delta=50)

    def test_chicago_to_houston(self):
        """Chicago to Houston is approximately 1,090 miles."""
        dist = haversine_distance(41.8781, -87.6298, 29.7604, -95.3698)
        self.assertAlmostEqual(dist, 942.0, delta=50)

    def test_short_distance(self):
        """Two nearby points should give a small distance."""
        dist = haversine_distance(40.7128, -74.0060, 40.7589, -73.9851)
        self.assertGreater(dist, 0)
        self.assertLess(dist, 10)

    def test_symmetry(self):
        """Distance A→B should equal B→A."""
        d1 = haversine_distance(40.7128, -74.0060, 34.0522, -118.2437)
        d2 = haversine_distance(34.0522, -118.2437, 40.7128, -74.0060)
        self.assertAlmostEqual(d1, d2, places=5)


class CumulativeDistancesTests(TestCase):
    """Tests for cumulative distance computation along a route."""

    def test_single_point(self):
        coords = [(40.7128, -74.0060)]
        result = compute_cumulative_distances(coords)
        self.assertEqual(result, [0.0])

    def test_two_points(self):
        coords = [(40.7128, -74.0060), (34.0522, -118.2437)]
        result = compute_cumulative_distances(coords)
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0], 0.0)
        self.assertGreater(result[1], 0)

    def test_monotonically_increasing(self):
        coords = [
            (40.7128, -74.0060),
            (39.9526, -75.1652),
            (39.2904, -76.6122),
            (38.9072, -77.0369),
        ]
        result = compute_cumulative_distances(coords)
        for i in range(1, len(result)):
            self.assertGreater(result[i], result[i - 1])


class FindStationsNearRouteTests(TestCase):
    """Tests for spatial filtering of stations near a route."""

    def setUp(self):
        # Simple route: New York to Philadelphia
        self.route = [
            (40.7128, -74.0060),
            (40.3000, -74.5000),
            (39.9526, -75.1652),
        ]
        self.stations = [
            {
                "id": 1, "name": "Close Station", "city": "Trenton", "state": "NJ",
                "latitude": 40.2206, "longitude": -74.7597,
                "price_per_gallon": 3.299, "address": "", "fuel_type": "Regular",
            },
            {
                "id": 2, "name": "Far Station", "city": "Boston", "state": "MA",
                "latitude": 42.3601, "longitude": -71.0589,
                "price_per_gallon": 3.899, "address": "", "fuel_type": "Regular",
            },
        ]

    def test_close_station_included(self):
        result = find_stations_near_route(self.route, self.stations, max_distance_miles=50)
        names = [s["name"] for s in result]
        self.assertIn("Close Station", names)

    def test_far_station_excluded(self):
        result = find_stations_near_route(self.route, self.stations, max_distance_miles=50)
        names = [s["name"] for s in result]
        self.assertNotIn("Far Station", names)

    def test_empty_route(self):
        result = find_stations_near_route([], self.stations)
        self.assertEqual(result, [])

    def test_empty_stations(self):
        result = find_stations_near_route(self.route, [])
        self.assertEqual(result, [])

    def test_enriched_with_distance(self):
        result = find_stations_near_route(self.route, [self.stations[0]], max_distance_miles=100)
        if result:
            self.assertIn("distance_from_route_miles", result[0])
            self.assertIn("closest_route_index", result[0])


# ─────────────────────────────────────────────────────────────────────────────
# Fuel Optimizer Tests
# ─────────────────────────────────────────────────────────────────────────────


def _make_station(name, city, state, lat, lon, price, dist_along=0):
    """Helper to create a station dict for tests."""
    return {
        "id": 1, "name": name, "city": city, "state": state,
        "latitude": lat, "longitude": lon, "price_per_gallon": price,
        "address": "", "fuel_type": "Regular",
        "distance_along_route": dist_along,
        "closest_route_index": 0,
        "distance_from_route_miles": 5.0,
    }


class GreedyFuelPlanTests(TestCase):
    """Unit tests for the core greedy algorithm."""

    def _run_plan(self, stations, total_distance, max_range=500, mpg=10):
        return _greedy_fuel_plan(
            stations_along_route=stations,
            total_distance_miles=total_distance,
            max_range_miles=max_range,
            mpg=mpg,
        )

    def test_no_stops_needed_short_trip(self):
        """If trip is within tank range, no stops needed."""
        stations = [
            _make_station("Station A", "Midpoint", "OH", 40.0, -83.0, 3.299, dist_along=100),
        ]
        stops = self._run_plan(stations, total_distance=400, max_range=500)
        self.assertEqual(len(stops), 0)

    def test_single_stop_needed(self):
        """Trip of 600 miles with 500-mile range needs 1 stop."""
        stations = [
            _make_station("Midway", "Columbus", "OH", 39.96, -82.99, 3.299, dist_along=300),
            _make_station("Near End", "Cincinnati", "OH", 39.10, -84.51, 3.349, dist_along=550),
        ]
        stops = self._run_plan(stations, total_distance=600, max_range=500)
        self.assertGreaterEqual(len(stops), 1)

    def test_chooses_cheaper_station(self):
        """Should prefer the cheaper station when both are reachable."""
        stations = [
            _make_station("Cheap", "CheapCity", "OH", 39.0, -83.0, 2.999, dist_along=200),
            _make_station("Expensive", "ExpCity", "OH", 39.5, -83.5, 3.999, dist_along=250),
        ]
        stops = self._run_plan(stations, total_distance=800, max_range=500)
        if stops:
            # First stop should not be the expensive one when cheap is reachable
            first_stop_name = stops[0]["station_name"]
            self.assertEqual(first_stop_name, "Cheap")

    def test_stops_have_required_fields(self):
        """Each stop dict must contain all expected fields."""
        stations = [
            _make_station("Mid", "MidCity", "TX", 32.0, -97.0, 3.199, dist_along=300),
            _make_station("Near", "NearCity", "TX", 31.0, -97.5, 3.159, dist_along=700),
        ]
        stops = self._run_plan(stations, total_distance=1000, max_range=500)
        required_fields = {
            "stop_number", "station_name", "city", "state",
            "latitude", "longitude", "fuel_type", "price_per_gallon",
            "gallons_added", "cost_at_stop", "distance_from_start_miles",
            "fuel_remaining_miles_after",
        }
        for stop in stops:
            for field in required_fields:
                self.assertIn(field, stop, f"Missing field: {field}")

    def test_cost_calculation_correct(self):
        """cost_at_stop should equal gallons_added * price_per_gallon."""
        stations = [
            _make_station("Mid", "MidCity", "TX", 32.0, -97.0, 3.000, dist_along=300),
            _make_station("Near", "NearCity", "TX", 31.0, -97.5, 3.000, dist_along=700),
        ]
        stops = self._run_plan(stations, total_distance=1000, max_range=500)
        for stop in stops:
            expected_cost = round(stop["gallons_added"] * stop["price_per_gallon"], 2)
            self.assertAlmostEqual(stop["cost_at_stop"], expected_cost, places=1)


# ─────────────────────────────────────────────────────────────────────────────
# Serializer Tests
# ─────────────────────────────────────────────────────────────────────────────


class RouteRequestSerializerTests(TestCase):
    """Tests for request validation."""

    def _get_serializer(self, data):
        from .serializers import RouteRequestSerializer
        return RouteRequestSerializer(data=data)

    def test_valid_data(self):
        s = self._get_serializer({"start": "New York, NY", "finish": "Los Angeles, CA"})
        self.assertTrue(s.is_valid())

    def test_missing_start(self):
        s = self._get_serializer({"finish": "Los Angeles, CA"})
        self.assertFalse(s.is_valid())
        self.assertIn("start", s.errors)

    def test_missing_finish(self):
        s = self._get_serializer({"start": "New York, NY"})
        self.assertFalse(s.is_valid())
        self.assertIn("finish", s.errors)

    def test_same_start_and_finish(self):
        s = self._get_serializer({"start": "Chicago, IL", "finish": "Chicago, IL"})
        self.assertFalse(s.is_valid())

    def test_blank_start(self):
        s = self._get_serializer({"start": "", "finish": "LA"})
        self.assertFalse(s.is_valid())

    def test_whitespace_trimmed(self):
        s = self._get_serializer({"start": "  New York  ", "finish": "  LA  "})
        self.assertTrue(s.is_valid())
        self.assertEqual(s.validated_data["start"], "New York")


# ─────────────────────────────────────────────────────────────────────────────
# API View Integration Tests
# ─────────────────────────────────────────────────────────────────────────────


class RouteViewTests(APITestCase):
    """Integration tests for the /api/route/ endpoint."""

    @classmethod
    def setUpTestData(cls):
        """Create test fuel stations in the DB."""
        FuelStation.objects.bulk_create([
            FuelStation(
                name="Test Station A", city="Trenton", state="NJ",
                latitude=40.2206, longitude=-74.7597, price_per_gallon=Decimal("3.299"),
            ),
            FuelStation(
                name="Test Station B", city="Philadelphia", state="PA",
                latitude=39.9526, longitude=-75.1652, price_per_gallon=Decimal("3.399"),
            ),
            FuelStation(
                name="Test Station C", city="Baltimore", state="MD",
                latitude=39.2904, longitude=-76.6122, price_per_gallon=Decimal("3.249"),
            ),
        ])

    def _mock_route_data(self):
        """Return a mock ORS route response for NY → DC."""
        return {
            "geometry": {
                "type": "LineString",
                "coordinates": [
                    [-74.0060, 40.7128], [-74.5000, 40.3000],
                    [-75.1652, 39.9526], [-76.6122, 39.2904],
                    [-77.0369, 38.9072],
                ],
            },
            "route_coordinates": [
                (40.7128, -74.0060), (40.3000, -74.5000),
                (39.9526, -75.1652), (39.2904, -76.6122),
                (38.9072, -77.0369),
            ],
            "distance_meters": 362000,
            "distance_miles": 224.9,
            "duration_seconds": 14400,
            "duration_hours": 4.0,
            "start_coords": (40.7128, -74.0060),
            "end_coords": (38.9072, -77.0369),
            "bbox": [-77.0369, 38.9072, -74.0060, 40.7128],
        }

    def test_missing_start_returns_400(self):
        response = self.client.post(
            "/api/route/", {"finish": "Los Angeles, CA"}, format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_missing_finish_returns_400(self):
        response = self.client.post(
            "/api/route/", {"start": "New York, NY"}, format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_same_start_finish_returns_400(self):
        response = self.client.post(
            "/api/route/",
            {"start": "Chicago, IL", "finish": "Chicago, IL"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    @patch("route.views.get_route")
    def test_successful_route_response_structure(self, mock_get_route):
        mock_get_route.return_value = self._mock_route_data()
        response = self.client.post(
            "/api/route/",
            {"start": "New York, NY", "finish": "Washington, DC"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()

        # Check top-level keys
        self.assertIn("success", data)
        self.assertTrue(data["success"])
        self.assertIn("route", data)
        self.assertIn("geometry", data)
        self.assertIn("fuel_stops", data)
        self.assertIn("summary", data)

        # Check route fields
        route = data["route"]
        self.assertIn("total_distance_miles", route)
        self.assertIn("total_duration_hours", route)

        # Check summary fields
        summary = data["summary"]
        self.assertIn("total_fuel_stops", summary)
        self.assertIn("total_gallons", summary)
        self.assertIn("total_fuel_cost_usd", summary)
        self.assertIn("avg_price_per_gallon", summary)

    @patch("route.views.get_route", side_effect=ORSError("API key missing"))
    def test_ors_error_returns_502(self, mock_get_route):
        response = self.client.post(
            "/api/route/",
            {"start": "New York, NY", "finish": "Los Angeles, CA"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_502_BAD_GATEWAY)
        data = response.json()
        self.assertFalse(data["success"])
        self.assertIn("error", data)

    def test_health_endpoint(self):
        response = self.client.get("/api/health/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()
        self.assertIn("status", data)
        self.assertIn("database", data)
        self.assertIn("fuel_stations_loaded", data)
