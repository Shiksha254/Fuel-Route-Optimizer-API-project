"""
URL configuration for fuel_route_api project.
"""

from django.contrib import admin
from django.urls import path, include
from django.views.generic import TemplateView

urlpatterns = [
    path("", TemplateView.as_view(template_name="route/welcome.html"), name="welcome"),
    path("admin/", admin.site.urls),
    path("api/", include("route.urls")),
]
