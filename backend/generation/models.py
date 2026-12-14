from __future__ import annotations

from django.db.models import CharField, Model

from project_manage.settings.components.database import DataBaseSchems, get_database_table_name


class GenerationSettings(Model):
    model_key = CharField("Модель правок", max_length=200, blank=True, default="")

    class Meta:
        db_table = get_database_table_name(DataBaseSchems.SCHEDULE, "generation_settings")
        verbose_name = "Настройки генерации"
        verbose_name_plural = "Настройки генерации"
