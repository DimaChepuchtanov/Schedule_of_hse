import logging
from functools import wraps
from json import loads

from django.db import transaction
from django.http import HttpRequest, JsonResponse
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from .models import Schedule
from .services.editor import (
    EditError,
    add_comment,
    find_open_draft,
    is_draft,
    move_lesson,
    open_draft,
    publish_draft,
)
from .services.editor_lessons import overlapping_lesson_ids, read_editable_schedule
from .services.xlsx_reader import ScheduleFormatError
from .views import json_response

logger = logging.getLogger(__name__)


def editor_access(*, admin_only=False):
    def decorate(view):
        @wraps(view)
        @csrf_protect
        def wrapped(request, *args, **kwargs):
            user = request.user
            if not user.is_authenticated:
                return json_response({"detail": "Войдите, чтобы открыть расписание."}, status=401)
            if not user.is_active or (admin_only and not user.is_superuser):
                return json_response({"detail": "У вас нет права на это действие."}, status=403)
            try:
                return view(request, *args, **kwargs)
            except Schedule.DoesNotExist:
                return json_response({"detail": "Версия расписания не найдена."}, status=404)
            except EditError as error:
                data = {"detail": str(error)}
                if error.conflicts:
                    data["conflicts"] = error.conflicts
                if error.overlap_lesson_ids:
                    data["overlap_lesson_ids"] = error.overlap_lesson_ids
                return json_response(data, status=error.status)
            except (OSError, ScheduleFormatError):
                logger.exception("Не удалось обработать файл версии расписания.")
                return json_response({"detail": "Файл расписания недоступен."}, status=503)

        return wrapped

    return decorate


def _body(request: HttpRequest) -> dict:
    try:
        data = loads(request.body)
    except ValueError as error:
        raise EditError("Не удалось прочитать JSON.", status=400) from error
    if not isinstance(data, dict):
        raise EditError("Ожидается объект JSON.", status=400)
    return data


def _checksum(data: dict) -> str:
    value = data.get("checksum")
    if not isinstance(value, str) or len(value) > 64:
        raise EditError("Укажите контрольную сумму открытой версии.", status=400)
    return value


def _version(version: Schedule) -> dict:
    module = version.module
    return {
        "uuid": version.pk,
        "module_id": version.module_id,
        "module_number": module.number if module else None,
        "academic_year": module.academic_year if module else None,
        "kind": version.kind,
        "week_start": version.week_start,
        "revision": version.revision,
        "status": "published"
        if version.is_published
        else "draft"
        if is_draft(version)
        else "withdrawn",
        "checksum": version.checksum,
        "parent_version_id": version.parent_version_id,
    }


def _comment(comment) -> dict:
    author = comment.author
    return {
        "id": comment.pk,
        "lesson_uuid": comment.lesson_uuid,
        "author": (author.display_name or author.login) if author else "Удалённый пользователь",
        "text": comment.text,
        "created_at": comment.created_at,
    }


@require_GET
@editor_access()
def editor_detail(request: HttpRequest, version_id) -> JsonResponse:
    with transaction.atomic():
        # Keep the workbook available while a concurrent move replaces the draft file.
        version = Schedule.objects.select_for_update().get(pk=version_id)
        schedule = read_editable_schedule(version)
        comments = [_comment(comment) for comment in version.comments.select_related("author")]
        review_draft = find_open_draft(version)
        is_admin = request.user.is_superuser
        can_edit = is_admin and is_draft(version) and version.module_id is not None
        return json_response(
            {
                "version": _version(version),
                "schedule": schedule,
                "comments": comments,
                "overlap_lesson_ids": overlapping_lesson_ids(schedule),
                "draft_version_id": review_draft.pk if review_draft else None,
                "permissions": {
                    "can_open_draft": is_admin
                    and version.is_published
                    and version.module_id is not None,
                    "can_move": can_edit,
                    "can_publish": can_edit,
                    "can_comment": is_draft(version),
                },
                "incomplete_entries": sum(
                    not entry["teachers"] or not entry["room"] or not entry["building"]
                    for entry in schedule["entries"]
                ),
            }
        )


@require_POST
@editor_access(admin_only=True)
def editor_draft(request: HttpRequest, version_id) -> JsonResponse:
    draft, created = open_draft(version_id)
    return json_response({"version": _version(draft)}, status=201 if created else 200)


@require_http_methods(["PATCH"])
@editor_access(admin_only=True)
def editor_move(request: HttpRequest, version_id, lesson_id) -> JsonResponse:
    data = _body(request)
    day, period = data.get("date"), data.get("period")
    if not isinstance(day, str) or type(period) is not int:
        raise EditError("Укажите дату и номер пары.", status=400)
    draft, overlap_lesson_ids = move_lesson(
        version_id, lesson_id, day=day, period=period, checksum=_checksum(data)
    )
    return json_response({"version": _version(draft), "overlap_lesson_ids": overlap_lesson_ids})


@require_POST
@editor_access()
def editor_comment(request: HttpRequest, version_id, lesson_id) -> JsonResponse:
    text = _body(request).get("text")
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 2000:
        raise EditError("Введите комментарий длиной от 1 до 2000 символов.", status=400)
    comment = add_comment(version_id, lesson_id, author=request.user, text=text.strip())
    return json_response({"comment": _comment(comment)}, status=201)


@require_POST
@editor_access(admin_only=True)
def editor_publish(request: HttpRequest, version_id) -> JsonResponse:
    version = publish_draft(version_id, checksum=_checksum(_body(request)))
    return json_response({"version": _version(version)})
