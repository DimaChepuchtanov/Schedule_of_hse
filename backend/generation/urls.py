from django.urls import path

from .views import generation_settings, run_generation, update_generation_settings

urlpatterns = [
    path("api/generation/settings/", generation_settings, name="generation-settings"),
    path(
        "api/generation/settings/update/",
        update_generation_settings,
        name="generation-settings-update",
    ),
    path("api/generation/run/", run_generation, name="generation-run"),
]
