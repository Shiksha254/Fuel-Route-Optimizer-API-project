"""
views.py — API endpoint views.

Endpoints:
  POST /api/route/   → RouteView   — Main fuel-route optimization endpoint
  GET  /api/health/  → HealthView  — Simple health check for monitoring
"""

import logging
import time

from django.conf import settings
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import FuelStation
from .serializers import RouteRequestSerializer
from .services.fuel import plan_fuel_stops
from .services.routing import ORSError, get_route

logger = logging.getLogger(__name__)


class RouteView(APIView):
    """
    POST /api/route/
    

    Takes a start and finish location (both within the USA) and returns:
      - The full driving route geometry (GeoJSON LineString)
      - Optimal fuel stops along the route (cost-effective, within 500-mile range)
      - Total fuel cost (at 10 MPG)

    Request body (JSON):
        {
            "start": "New York, NY",
            "finish": "Los Angeles, CA"
        }

    Response (JSON):
        {
            "success": true,
            "route": { ... },
            "geometry": { "type": "LineString", "coordinates": [...] },
            "fuel_stops": [ { ... }, ... ],
            "summary": { ... },
            "meta": { ... }
        }
    """

    def post(self, request: Request) -> Response:
        t_start = time.perf_counter()

        # Validate request
        serializer = RouteRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(
                {"success": False, "errors": serializer.errors},
                status=status.HTTP_400_BAD_REQUEST,
            )

        start_location: str = serializer.validated_data["start"]
        finish_location: str = serializer.validated_data["finish"]

        logger.info("Route request: '%s' → '%s'", start_location, finish_location)

        # Fetch route geometry from ORS
        try:
            route_data = get_route(start_location, finish_location)
        except ORSError as e:
            logger.error("ORS error: %s", str(e))
            return Response(
                {"success": False, "error": str(e)},
                status=status.HTTP_502_BAD_GATEWAY,
            )
        except Exception as e:
            logger.exception("Unexpected error fetching route")
            return Response(
                {"success": False, "error": f"Routing service error: {str(e)}"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        # Load fuel stations from local DB
        stations = list(FuelStation.objects.values(
            "id", "name", "address", "city", "state",
            "latitude", "longitude", "price_per_gallon", "fuel_type",
        ))
        
        for s in stations:
            s["price_per_gallon"] = float(s["price_per_gallon"])

        logger.info("Loaded %d fuel stations from database", len(stations))

        # Run fuel stop optimizer
        max_range = getattr(settings, "VEHICLE_MAX_RANGE_MILES", 500)
        mpg = getattr(settings, "VEHICLE_MPG", 10)
        search_radius = getattr(settings, "STATION_SEARCH_RADIUS_MILES", 30)

        fuel_plan = plan_fuel_stops(
            route_coordinates=route_data["route_coordinates"],
            stations=stations,
            max_range_miles=max_range,
            mpg=mpg,
            search_radius_miles=search_radius,
        )

        # Build response
        total_distance = route_data["distance_miles"]
        total_cost = fuel_plan["total_cost"]
        total_gallons = fuel_plan["total_gallons"]

        start_lat, start_lon = route_data["start_coords"]
        end_lat, end_lon = route_data["end_coords"]

        response_data = {
            "success": True,
            "route": {
                "start": start_location,
                "finish": finish_location,
                "total_distance_miles": total_distance,
                "total_duration_hours": route_data["duration_hours"],
                "start_latitude": round(start_lat, 6),
                "start_longitude": round(start_lon, 6),
                "end_latitude": round(end_lat, 6),
                "end_longitude": round(end_lon, 6),
            },
            "geometry": route_data["geometry"],
            "fuel_stops": fuel_plan["stops"],
            "summary": {
                "total_fuel_stops": len(fuel_plan["stops"]),
                "total_gallons": total_gallons,
                "total_fuel_cost_usd": total_cost,
                "avg_price_per_gallon": fuel_plan["avg_price_per_gallon"],
                "cost_per_mile": round(total_cost / total_distance, 4) if total_distance > 0 else 0,
            },
            "meta": {
                "vehicle_max_range_miles": max_range,
                "vehicle_mpg": mpg,
                "processing_time_ms": round((time.perf_counter() - t_start) * 1000, 1),
            },
        }

        if "warning" in fuel_plan:
            response_data["warning"] = fuel_plan["warning"]

        elapsed_ms = round((time.perf_counter() - t_start) * 1000, 1)
        logger.info(
            "Route '%s' → '%s' computed in %s ms. Stops: %d, Cost: $%.2f",
            start_location, finish_location,
            elapsed_ms, len(fuel_plan["stops"]), total_cost,
        )

        return Response(response_data, status=status.HTTP_200_OK)


class HealthView(APIView):
    """
    GET /api/health/

    Returns the operational status of the API, including database connectivity
    and whether fuel station data is loaded.  Useful for monitoring and for
    confirming the server is ready before running Postman demos.

    Response (JSON):
        {
            "status": "healthy",
            "database": "ok",
            "ors_api_key_configured": true,
            "fuel_stations_loaded": 530
        }
    """

    def get(self, request: Request) -> Response:
        # Check database connectivity and fuel station count
        try:
            station_count = FuelStation.objects.count()
            db_status = "ok"
        except Exception as e:
            logger.error("Health check DB error: %s", str(e))
            station_count = 0
            db_status = f"error: {str(e)}"

        ors_key_configured = bool(getattr(settings, "ORS_API_KEY", ""))

        overall_status = "healthy" if db_status == "ok" else "degraded"

        return Response(
            {
                "status": overall_status,
                "database": db_status,
                "ors_api_key_configured": ors_key_configured,
                "fuel_stations_loaded": station_count,
            },
            status=status.HTTP_200_OK,
        )
