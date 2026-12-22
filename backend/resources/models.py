from __future__ import annotations

from django.db.models import CharField, Model, PositiveSmallIntegerField, TextField

from project_manage.settings.components.database import DataBaseSchems, get_database_table_name


class StudyGroup(Model):
    direction = CharField("Направление", max_length=100)
    course = PositiveSmallIntegerField("Курс")
    code = CharField("Код группы", max_length=50)
    subgroup = CharField("Код подгруппы", max_length=50, blank=True, default="")
    size = PositiveSmallIntegerField("Численность")

    class Meta:
        db_table = get_database_table_name(DataBaseSchems.SOURCES, "study_group")
        verbose_name = "Группа"
        verbose_name_plural = "Группы"
        ordering = ["direction", "course", "code"]


class StudyPlanRow(Model):
    subject = CharField("Предмет", max_length=300)
    direction = CharField("Направление", max_length=100)
    course = PositiveSmallIntegerField("Курс")
    lesson_type = CharField("Вид занятия", max_length=100)
    audience = CharField("Для кого", max_length=300)
    hours = PositiveSmallIntegerField("Часы")
    room_requirement = CharField("Требования к аудитории", max_length=200, blank=True, default="")

    class Meta:
        db_table = get_database_table_name(DataBaseSchems.SOURCES, "study_plan_row")
        verbose_name = "Строка учебного плана"
        verbose_name_plural = "Учебный план"


class TeacherWorkload(Model):
    subject = CharField("Предмет", max_length=300)
    teacher_code = CharField("Код преподавателя", max_length=50)
    teacher_name = CharField("Преподаватель", max_length=200)
    lecture_hours = PositiveSmallIntegerField("Лекции, часы")
    seminar_hours = PositiveSmallIntegerField("Семинары, часы")
    restrictions = TextField("Ограничения", blank=True, default="")
    direction = CharField("Направление", max_length=100)
    course = PositiveSmallIntegerField("Курс")

    class Meta:
        db_table = get_database_table_name(DataBaseSchems.SOURCES, "teacher_workload")
        verbose_name = "Нагрузка преподавателя"
        verbose_name_plural = "Нагрузка"
