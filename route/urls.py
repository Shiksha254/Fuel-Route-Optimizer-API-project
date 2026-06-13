"""
URL configuration for the route app.

Endpoints:
  POST /api/route/   — Fuel-route optimization
  GET  /api/health/  — Health check
"""

from django.urls import path

from .views import HealthView, RouteView

app_name = "route"

urlpatterns = [
    path("route/", RouteView.as_view(), name="route"),
    path("health/", HealthView.as_view(), name="health"),
]
