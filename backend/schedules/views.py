from __future__ import annotations

import logging
from datetime import date
from re import fullmatch

from django.core.paginator import Paginator
from django.db.models import Case, CharField, F, Value, When
from django.http import HttpRequest, JsonResponse
from django.views.decorators.http import require_GET
from redis.exceptions import RedisError

from .models import Schedule
from .models.schedule import KindChoice
from .services.public_schedule import get_public_schedule
from .services.xlsx_reader import ScheduleFormatError

logger = logging.getLogger(__name__)


def json_response(data: dict, *, status: int = 200) -> JsonResponse:
    return JsonResponse(
        data,
        status=status,
        json_dumps_params={"ensure_ascii": False},
        # Актуальность данных контролируем на сервере через БД и Redis.
        headers={"Cache-Control": "no-store"},
    )


def parse_period(
    request: HttpRequest,
) -> tuple[int, str, date | None]:
    try:
        module_id = int(request.GET.get("module_id", ""))
    except (TypeError, ValueError) as error:
        raise ValueError("Укажи корректный module_id.") from error

    if module_id <= 0:
        raise ValueError("module_id должен быть больше нуля.")

    kind = request.GET.get("kind", "").strip().upper()

    if kind not in {"BASE", "WEEKLY"}:
        raise ValueError("kind должен быть BASE или WEEKLY.")

    raw_week = request.GET.get("week_start", "").strip()

    if kind == "BASE":
        if raw_week:
            raise ValueError("Для базового расписания week_start не задаётся.")

        return module_id, kind, None

    if not fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", raw_week):
        raise ValueError("Для недельного расписания укажи week_start: YYYY-MM-DD.")

    try:
        week_start = date.fromisoformat(raw_week)
    except ValueError as error:
        raise ValueError("Указана некорректная дата.") from error

    if week_start.weekday() != 0:
        raise ValueError("week_start должен быть понедельником.")

    return module_id, kind, week_start


@require_GET
def schedule_history(request: HttpRequest) -> JsonResponse:
    if not request.user.is_authenticated:
        return json_response(
            {"detail": "Войдите, чтобы посмотреть историю расписаний."}, status=401
        )
    if not request.user.is_active:
        return json_response({"detail": "Доступ к истории расписаний закрыт."}, status=403)

    kind = request.GET.get("kind", "").strip().upper()
    status = request.GET.get("status", "").strip().lower()
    if (kind and kind not in KindChoice.values) or status not in {
        "",
        "draft",
        "published",
        "withdrawn",
    }:
        return json_response({"detail": "Указан неизвестный тип или статус."}, status=400)

    try:
        page_size = int(request.GET.get("page_size", "20"))
    except ValueError:
        return json_response({"detail": "Размер страницы должен быть числом."}, status=400)
    if not 1 <= page_size <= 100:
        return json_response({"detail": "Размер страницы должен быть от 1 до 100."}, status=400)

    versions = Schedule.objects.annotate(
        status=Case(
            When(is_published=True, then=Value("published")),
            When(published_at__isnull=False, then=Value("withdrawn")),
            default=Value("draft"),
            output_field=CharField(),
        ),
    )
    if kind:
        versions = versions.filter(kind=kind)
    if status:
        versions = versions.filter(status=status)

    rows = versions.order_by("-created_at", "-uuid").values(
        "uuid",
        "module_id",
        "kind",
        "week_start",
        "revision",
        "status",
        "created_at",
        module_number=F("module__number"),
        academic_year=F("module__academic_year"),
    )
    paginator = Paginator(rows, page_size)
    page = paginator.get_page(request.GET.get("page", "1"))
    return json_response(
        {
            "results": list(page),
            "count": paginator.count,
            "page": page.number,
            "page_size": page_size,
            "pages": paginator.num_pages,
        }
    )


@require_GET
def published_versions(request: HttpRequest) -> JsonResponse:
    versions = (
        Schedule.objects.filter(is_published=True)
        .order_by("module_id", "kind", "-week_start", "-revision")
        .values(
            "uuid",
            "module_id",
            "kind",
            "week_start",
            "revision",
            "created_at",
            "published_at",
        )
    )

    return json_response({"results": list(versions)})


@require_GET
def published_schedule(request: HttpRequest) -> JsonResponse:
    try:
        module_id, kind, week_start = parse_period(request)
    except ValueError as error:
        return json_response({"detail": str(error)}, status=400)

    try:
        data = get_public_schedule(
            module_id=module_id,
            kind=kind,
            week_start=week_start,
        )

    except Schedule.DoesNotExist:
        return json_response(
            {"detail": "Расписание выбранного периода ещё не опубликовано."},
            status=404,
        )

    except Schedule.MultipleObjectsReturned:
        logger.exception("Для одного периода найдено несколько опубликованных расписаний.")
        return json_response(
            {"detail": "Не удалось однозначно выбрать расписание."},
            status=503,
        )

    except (ScheduleFormatError, OSError):
        logger.exception("Не удалось прочитать опубликованный XLSX.")
        return json_response(
            {"detail": "Файл расписания временно недоступен."},
            status=503,
        )

    except RedisError:
        logger.exception("Redis недоступен.")
        return json_response(
            {"detail": "Сервис расписания временно недоступен."},
            status=503,
        )

    return json_response(data)
