"""
serializers.py — DRF serializers for request validation and response shaping.
"""

from rest_framework import serializers


class RouteRequestSerializer(serializers.Serializer):
    """
    Validates the incoming POST /api/route/ request body.

    Both `start` and `finish` must be non-empty US location strings.
    """

    start = serializers.CharField(
        max_length=255,
        min_length=2,
        trim_whitespace=True,
        help_text="Start location within the USA (e.g. 'New York, NY')",
        error_messages={
            "required": "A 'start' location is required.",
            "blank": "'start' location cannot be blank.",
            "min_length": "'start' must be at least 2 characters.",
        },
    )
    finish = serializers.CharField(
        max_length=255,
        min_length=2,
        trim_whitespace=True,
        help_text="Finish location within the USA (e.g. 'Los Angeles, CA')",
        error_messages={
            "required": "A 'finish' location is required.",
            "blank": "'finish' location cannot be blank.",
            "min_length": "'finish' must be at least 2 characters.",
        },
    )

    def validate(self, attrs: dict) -> dict:
        """Cross-field validation: start and finish must differ."""
        if attrs["start"].lower() == attrs["finish"].lower():
            raise serializers.ValidationError(
                "'start' and 'finish' locations must be different."
            )
        return attrs


class FuelStopSerializer(serializers.Serializer):
    """Serializes a single fuel stop in the response."""

    stop_number = serializers.IntegerField()
    station_name = serializers.CharField()
    address = serializers.CharField(allow_blank=True)
    city = serializers.CharField()
    state = serializers.CharField()
    latitude = serializers.FloatField()
    longitude = serializers.FloatField()
    fuel_type = serializers.CharField()
    price_per_gallon = serializers.FloatField()
    gallons_added = serializers.FloatField()
    cost_at_stop = serializers.FloatField()
    distance_from_start_miles = serializers.FloatField()
    fuel_remaining_miles_after = serializers.FloatField()


class RouteSummarySerializer(serializers.Serializer):
    """Serializes route-level information."""

    start = serializers.CharField()
    finish = serializers.CharField()
    total_distance_miles = serializers.FloatField()
    total_duration_hours = serializers.FloatField()
    start_latitude = serializers.FloatField()
    start_longitude = serializers.FloatField()
    end_latitude = serializers.FloatField()
    end_longitude = serializers.FloatField()


class FuelSummarySerializer(serializers.Serializer):
    """Serializes the fuel cost summary."""

    total_fuel_stops = serializers.IntegerField()
    total_gallons = serializers.FloatField()
    total_fuel_cost_usd = serializers.FloatField()
    avg_price_per_gallon = serializers.FloatField()
    cost_per_mile = serializers.FloatField()


class RouteResponseSerializer(serializers.Serializer):
    """
    Full API response serializer.

    This is used to validate and document the response shape.
    In views.py the dict is constructed directly for speed.
    """

    success = serializers.BooleanField()
    route = RouteSummarySerializer()
    geometry = serializers.DictField(help_text="GeoJSON LineString of the full route")
    fuel_stops = FuelStopSerializer(many=True)
    summary = FuelSummarySerializer()
