"""
Django admin registration for the route app.
"""

from django.contrib import admin

from .models import FuelStation


@admin.register(FuelStation)
class FuelStationAdmin(admin.ModelAdmin):
    list_display = ["name", "city", "state", "price_per_gallon", "fuel_type", "latitude", "longitude"]
    list_filter = ["state", "fuel_type"]
    search_fields = ["name", "city", "state", "address"]
    ordering = ["state", "city", "price_per_gallon"]
    list_per_page = 100

    fieldsets = (
        ("Station Info", {
            "fields": ("name", "address", "city", "state", "fuel_type"),
        }),
        ("Location", {
            "fields": ("latitude", "longitude"),
        }),
        ("Pricing", {
            "fields": ("price_per_gallon",),
        }),
    )
