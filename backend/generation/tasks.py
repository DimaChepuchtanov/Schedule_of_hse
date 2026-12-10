from hashlib import sha256
from pathlib import Path

from celery import shared_task
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction
from django.db.models import Max

from schedules.models.schedule import KindChoice, Schedule
from sources.models import AcademicModule


@shared_task
def test_generate_base_schedule(source_name: str = "base-template.xlsx") -> str:
    xlsx_bytes = Path("/app/schedule-input/schedule.xlsx").read_bytes()

    schedule = Schedule(
        kind=KindChoice.BASE,
        week_start=None,
        checksum=sha256(xlsx_bytes).hexdigest(),
        is_published=True
    )

    try:
        with transaction.atomic():
            module = AcademicModule.objects.select_for_update().get(
                number=1,
                academic_year=2025,
            )
            versions = Schedule.objects.filter(module=module, kind=KindChoice.BASE)
            last_revision = versions.aggregate(last=Max("revision"))["last"]
            
            schedule.module = module
            schedule.revision = (last_revision or 0) + 1
            schedule.xlsx_file.save(
                "base-schedule.xlsx",
                ContentFile(xlsx_bytes),
                save=False,
            )
            schedule.save(force_insert=True)
    except Exception:
        if schedule.xlsx_file:
            schedule.xlsx_file.delete(save=False)
        raise

    return str(schedule.pk)