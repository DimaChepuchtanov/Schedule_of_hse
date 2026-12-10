from django.urls import path

from . import editor_views
from .views import published_schedule, published_versions, schedule_history

app_name = "schedules"

urlpatterns = [
    path("versions/<uuid:version_id>/", editor_views.editor_detail, name="editor-detail"),
    path("versions/<uuid:version_id>/draft/", editor_views.editor_draft, name="editor-draft"),
    path("versions/<uuid:version_id>/publish/", editor_views.editor_publish, name="editor-publish"),
    path(
        "versions/<uuid:version_id>/lessons/<uuid:lesson_id>/",
        editor_views.editor_move,
        name="editor-move",
    ),
    path(
        "versions/<uuid:version_id>/lessons/<uuid:lesson_id>/comments/",
        editor_views.editor_comment,
        name="editor-comment",
    ),
    path(
        "",
        published_versions,
        name="published-versions",
    ),
    path(
        "published/",
        published_schedule,
        name="published-schedule",
    ),
    path("history/", schedule_history, name="history"),
]
