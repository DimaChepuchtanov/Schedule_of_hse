from django.conf import settings
from django.db.models import (
    CASCADE,
    SET_NULL,
    CharField,
    DateTimeField,
    ForeignKey,
    Model,
    UUIDField,
)

from project_manage.settings.components.database import DataBaseSchems, get_database_table_name

from .schedule import Schedule


class ScheduleComment(Model):
    schedule_version = ForeignKey(Schedule, on_delete=CASCADE, related_name="comments")
    lesson_uuid = UUIDField()
    author = ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=SET_NULL,
        null=True,
        related_name="schedule_comments",
    )
    text = CharField(max_length=2000)
    created_at = DateTimeField(auto_now_add=True)

    class Meta:
        db_table = get_database_table_name(DataBaseSchems.SCHEDULE, "schedule_comment")
        ordering = ["created_at", "pk"]
