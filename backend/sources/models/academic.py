
from __future__ import annotations

from typing import override

from django.db.models import QuerySet, ForeignKey, PositiveSmallIntegerField, Model, BigAutoField, PROTECT, DateField, UniqueConstraint, CheckConstraint, Q, F, Manager

from project_manage.settings.components.database import (
    DataBaseSchems,
    get_database_table_name,
)

class AcademicQuerySet(QuerySet['AcademicModule']): 
    def get_date_of_module(self, number: int, academic_year: int) -> AcademicQuerySet:
        return self.filter(
            academic_year=academic_year,
            number=number
        )


class AcademicManager(Manager['AcademicModule']):
    @override
    def get_queryset(self):
        return AcademicQuerySet(
            model=self.model,
            using=self._db,
            hints=self._hints,
        )

    def get_date_of_module(self, number: int, academic_year: int) -> Any:
        return (
            self.get_queryset().
            get_date_of_module(
                number=number,
                academic_year=academic_year
            ).values(
                "starts_on",
                "ends_on"
            )
        )

class AcademicModule(Model):
    id = BigAutoField(
        primary_key=True,
        verbose_name="Идентификатор модуля",
    )

    university = ForeignKey(
        "sources.University",
        on_delete=PROTECT,
        related_name="academic_modules",
        verbose_name="Вуз",
    )

    academic_year = PositiveSmallIntegerField(
        verbose_name="Год начала учебного года",
        help_text="2026 означает учебный год 2026/2027.",
    )

    number = PositiveSmallIntegerField(
        verbose_name="Номер модуля",
        choices=[
            (1, "Первый модуль"),
            (2, "Второй модуль"),
            (3, "Третий модуль"),
            (4, "Четвёртый модуль"),
        ],
    )

    starts_on = DateField(verbose_name="Дата начала")
    ends_on = DateField(verbose_name="Дата окончания")

    objects = AcademicManager()

    def __str__(self) -> str:
        return f"{self.number} модуль, {self.academic_year}/{self.academic_year + 1}"

    class Meta:
        db_table = get_database_table_name(
            DataBaseSchems.SOURCES,
            "academic_module",
        )

        verbose_name = "Учебный модуль"
        verbose_name_plural = "Учебные модули"
        ordering = ["-academic_year", "number"]

        constraints = [
            UniqueConstraint(
                fields=["university", "academic_year", "number"],
                name="academic_module_unique_period",
            ),
            CheckConstraint(
                condition=Q(academic_year__gt=0),
                name="academic_module_positive_year",
            ),
            CheckConstraint(
                condition=Q(number__gte=1, number__lte=4),
                name="academic_module_number_range",
            ),
            CheckConstraint(
                condition=Q(ends_on__gte=F("starts_on")),
                name="academic_module_valid_dates",
            ),
        ]
