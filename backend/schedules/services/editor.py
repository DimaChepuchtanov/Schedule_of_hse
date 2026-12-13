import logging
from hashlib import sha256

from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Max
from django.db.models.functions import Coalesce
from django.utils import timezone

from schedules.models import Schedule, ScheduleComment
from schedules.models.schedule import KindChoice
from sources.models import AcademicModule

from .editor_lessons import move_conflicts, overlapping_lesson_ids, read_editable_schedule
from .editor_xlsx import write_editor_workbook

logger = logging.getLogger(__name__)


class EditError(ValueError):
    def __init__(
        self,
        detail: str,
        status: int = 409,
        *,
        conflicts: list[str] | None = None,
        overlap_lesson_ids: list[str] | None = None,
    ):
        super().__init__(detail)
        self.status = status
        self.conflicts = conflicts
        self.overlap_lesson_ids = overlap_lesson_ids


def is_draft(version: Schedule) -> bool:
    return not version.is_published and version.published_at is None


def _get_draft(version_id) -> Schedule:
    version = Schedule.objects.select_for_update().get(pk=version_id)
    if not is_draft(version):
        raise EditError("Откройте черновик правок для изменения расписания.")
    return version


def _lock_period(version_id) -> Schedule:
    module_id = Schedule.objects.values_list("module_id", flat=True).get(pk=version_id)
    if module_id is None:
        raise EditError("У версии расписания должен быть указан учебный модуль.")
    AcademicModule.objects.select_for_update().get(pk=module_id)
    return Schedule.objects.select_for_update().get(pk=version_id)


def _period_versions(version: Schedule):
    return Schedule.objects.filter(
        module_id=version.module_id, kind=version.kind, week_start=version.week_start
    )


def find_open_draft(source: Schedule) -> Schedule | None:
    if not source.is_published or source.module_id is None:
        return None
    return (
        _period_versions(source)
        .filter(parent_version=source, is_published=False, published_at__isnull=True)
        .order_by("-revision")
        .first()
    )


def _save_file(version: Schedule, data: dict) -> str:
    workbook = write_editor_workbook(data)
    version.xlsx_file.save("schedule.xlsx", ContentFile(workbook), save=False)
    version.checksum = sha256(workbook).hexdigest()
    return version.xlsx_file.name


def _remove_if_unused(name: str | None) -> None:
    if name:
        try:
            if not Schedule.objects.filter(xlsx_file=name).exists():
                Schedule._meta.get_field("xlsx_file").storage.delete(name)
        except Exception:
            logger.exception("Не удалось очистить файл версии расписания.")


def _lesson(data: dict, lesson_id) -> dict:
    for entry in data["entries"]:
        if entry["id"] == str(lesson_id):
            return entry
    raise EditError("Занятие не найдено в этой версии расписания.", status=404)


def _check_checksum(version: Schedule, checksum: str) -> None:
    if version.checksum != checksum:
        raise EditError("Черновик уже изменился. Обновите расписание и повторите действие.")


def open_draft(version_id) -> tuple[Schedule, bool]:
    saved_name = None
    try:
        with transaction.atomic():
            source = _lock_period(version_id)
            if is_draft(source):
                return source, False
            if not source.is_published:
                raise EditError("Откройте действующую опубликованную версию расписания.")
            existing = find_open_draft(source)
            if existing is not None:
                return existing, False

            data = read_editable_schedule(source)
            revision = _period_versions(source).aggregate(last=Max("revision"))["last"] or 0
            draft = Schedule(
                parent_version=source,
                module_id=source.module_id,
                kind=source.kind,
                week_start=source.week_start,
                revision=revision + 1,
            )
            saved_name = _save_file(draft, data)
            draft.save(force_insert=True)
        return draft, True
    except Exception:
        _remove_if_unused(saved_name)
        raise


def move_lesson(
    version_id, lesson_id, *, day: str, period: int, checksum: str
) -> tuple[Schedule, list[str]]:
    saved_name = None
    try:
        with transaction.atomic():
            draft = _get_draft(version_id)
            if draft.module_id is None:
                raise EditError("Укажите учебный модуль для переноса занятий.")
            _check_checksum(draft, checksum)
            data = read_editable_schedule(draft)
            if not any(item["date"] == day for item in data["days"]) or not any(
                item["period"] == period for item in data["times"]
            ):
                raise EditError("Выберите день и пару из этого расписания.", status=400)
            lesson = _lesson(data, lesson_id)
            if lesson["date"] == day and lesson["period"] == period:
                return draft, overlapping_lesson_ids(data)
            transfer_minutes = max(40, draft.module.university.transfer_minutes)
            conflicts, overlaps = move_conflicts(data, lesson, day, period, transfer_minutes)
            if conflicts:
                raise EditError(
                    "Занятие нельзя перенести в этот слот.",
                    conflicts=conflicts,
                    overlap_lesson_ids=[lesson["id"], *overlaps] if overlaps else None,
                )

            lesson["date"] = day
            lesson["period"] = period
            overlap_lesson_ids = overlapping_lesson_ids(data)
            old_name = draft.xlsx_file.name
            saved_name = _save_file(draft, data)
            draft.save(update_fields=["xlsx_file", "checksum"])
            transaction.on_commit(lambda: _remove_if_unused(old_name))
        return draft, overlap_lesson_ids
    except Exception:
        _remove_if_unused(saved_name)
        raise


def add_comment(version_id, lesson_id, *, author, text: str) -> ScheduleComment:
    with transaction.atomic():
        draft = _get_draft(version_id)
        _lesson(read_editable_schedule(draft), lesson_id)
        return ScheduleComment.objects.create(
            schedule_version=draft,
            lesson_uuid=lesson_id,
            author=author,
            text=text,
        )


def publish_draft(version_id, *, checksum: str) -> Schedule:
    with transaction.atomic():
        draft = _lock_period(version_id)
        _check_checksum(draft, checksum)
        if draft.is_published:
            return draft
        if not is_draft(draft):
            raise EditError("Опубликовать можно черновик расписания.")

        active = _period_versions(draft).filter(is_published=True)
        if (
            draft.parent_version_id is not None
            and not active.filter(pk=draft.parent_version_id).exists()
        ):
            raise EditError("Опубликована более новая версия. Откройте черновик на её основе.")
        data = read_editable_schedule(draft)
        if draft.kind == KindChoice.WEEKLY and (
            draft.week_start is None
            or draft.week_start.weekday() != 0
            or data["week"]["start"] != draft.week_start.isoformat()
        ):
            raise EditError("Учебная неделя файла не соответствует периоду расписания.")
        if draft.kind == KindChoice.BASE and draft.week_start is not None:
            raise EditError("Для базового расписания дата недели должна быть пустой.")

        active.update(is_published=False, published_at=Coalesce("published_at", "created_at"))
        draft.is_published = True
        draft.published_at = timezone.now()
        draft.save(update_fields=["is_published", "published_at"])
        return draft
