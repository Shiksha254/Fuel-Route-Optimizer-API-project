"""
Models for the route app.

FuelStation represents a gas station loaded from the CSV file.
"""

from django.db import models


class FuelStation(models.Model):
    """
    Represents a fuel station with its location and price information.
    Data is loaded from fuel_stations.csv via the load_fuel_stations management command.
    """

    name = models.CharField(max_length=255, help_text="Station/chain name")
    address = models.CharField(max_length=500, blank=True, default="")
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=2, help_text="Two-letter US state code")
    latitude = models.FloatField(db_index=True)
    longitude = models.FloatField(db_index=True)
    price_per_gallon = models.DecimalField(
        max_digits=5,
        decimal_places=3,
        help_text="Price per gallon in USD",
    )
    fuel_type = models.CharField(
        max_length=50,
        default="Regular",
        help_text="Fuel type (Regular, Premium, Diesel, etc.)",
    )

    class Meta:
        db_table = "fuel_stations"
        indexes = [
            models.Index(fields=["state"]),
            models.Index(fields=["latitude", "longitude"]),
        ]
        ordering = ["price_per_gallon"]
        verbose_name = "Fuel Station"
        verbose_name_plural = "Fuel Stations"

    def __str__(self) -> str:
        return f"{self.name} — {self.city}, {self.state} @ ${self.price_per_gallon}/gal"

    def to_dict(self) -> dict:
        """Return a plain dict representation for use in service layer."""
        return {
            "id": self.pk,
            "name": self.name,
            "address": self.address,
            "city": self.city,
            "state": self.state,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "price_per_gallon": float(self.price_per_gallon),
            "fuel_type": self.fuel_type,
        }
