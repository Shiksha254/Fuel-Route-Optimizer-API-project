"""
Management command: load_fuel_stations

Loads fuel station data from the CSV file (fuel_stations.csv) into the database.

Usage:
    python manage.py load_fuel_stations
    python manage.py load_fuel_stations --csv /path/to/custom.csv
    python manage.py load_fuel_stations --clear  # Clear existing data first
"""

import csv
import os
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from route.models import FuelStation


class Command(BaseCommand):
    help = "Load fuel station data from CSV file into the database."

    def add_arguments(self, parser):
        parser.add_argument(
            "--csv",
            type=str,
            default=None,
            help="Path to the CSV file. Defaults to fuel_stations.csv in project root.",
        )
        parser.add_argument(
            "--clear",
            action="store_true",
            default=False,
            help="Clear all existing fuel station records before loading.",
        )

    def handle(self, *args, **options):
        csv_path = options["csv"] or str(settings.FUEL_STATION_CSV)

        if not os.path.exists(csv_path):
            raise CommandError(
                f"CSV file not found: {csv_path}\n"
                "Please ensure fuel_stations.csv exists in the project root."
            )

        if options["clear"]:
            count = FuelStation.objects.count()
            FuelStation.objects.all().delete()
            self.stdout.write(self.style.WARNING(f"Cleared {count} existing records."))

        self.stdout.write(f"Loading fuel stations from: {csv_path}")

        stations_to_create = []
        skipped = 0
        row_num = 0

        with open(csv_path, newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)

            # Normalise header names (strip whitespace, lowercase)
            if reader.fieldnames:
                reader.fieldnames = [h.strip().lower() for h in reader.fieldnames]

            for row_num, row in enumerate(reader, start=2):  # start=2 (header is row 1)
                try:
                    station = self._parse_row(row, row_num)
                    if station:
                        stations_to_create.append(station)
                except Exception as e:
                    self.stderr.write(f"  Row {row_num}: skipped — {e}")
                    skipped += 1

        if not stations_to_create:
            self.stdout.write(self.style.ERROR("No valid rows found in CSV. Nothing loaded."))
            return

        # Bulk insert for performance
        with transaction.atomic():
            FuelStation.objects.bulk_create(
                stations_to_create,
                batch_size=500,
                ignore_conflicts=False,
            )

        loaded = len(stations_to_create)
        self.stdout.write(
            self.style.SUCCESS(
                f"SUCCESS: Loaded {loaded} fuel stations "
                f"({skipped} rows skipped)."
            )
        )

    def _parse_row(self, row: dict, row_num: int) -> FuelStation | None:
        """
        Parse a CSV row into a FuelStation instance.

        Handles multiple CSV column name variants so this command works
        with the provided file format as well as common alternatives.
        """
        def get(keys, required=True):
            """Try multiple possible column names."""
            for key in keys:
                val = row.get(key, "").strip()
                if val:
                    return val
            if required:
                raise ValueError(f"Missing required field (tried: {keys})")
            return ""

        try:
            name = get(["name", "station_name", "truckstop name", "truck_stop_name"])
            city = get(["city"])
            state = get(["state", "opis truckstop id"])
            lat_str = get(["latitude", "lat"])
            lon_str = get(["longitude", "lon", "long"])
            price_str = get(["price_per_gallon", "retail price", "price", "regular"])
        except ValueError as e:
            raise ValueError(str(e))

        # Validate and convert numeric fields
        try:
            lat = float(lat_str)
            lon = float(lon_str)
        except ValueError:
            raise ValueError(f"Invalid lat/lon: '{lat_str}', '{lon_str}'")

        # Basic USA bounds check
        if not (24.0 <= lat <= 50.0 and -125.0 <= lon <= -65.0):
            raise ValueError(f"Coordinates out of USA bounds: ({lat}, {lon})")

        try:
            price = Decimal(price_str.replace("$", "").replace(",", "").strip())
            if price <= 0 or price > 20:
                raise ValueError(f"Price ${price} looks unrealistic")
        except InvalidOperation:
            raise ValueError(f"Invalid price: '{price_str}'")

        address = get(["address", "street"], required=False)
        fuel_type = get(["fuel_type", "fuel type", "type"], required=False) or "Regular"

        # State should be 2-char code
        state = state[:2].upper() if len(state) >= 2 else state.upper()

        return FuelStation(
            name=name[:255],
            address=address[:500],
            city=city[:100],
            state=state[:2],
            latitude=lat,
            longitude=lon,
            price_per_gallon=price,
            fuel_type=fuel_type[:50],
        )
