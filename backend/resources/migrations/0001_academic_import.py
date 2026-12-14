from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="StudyGroup",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("direction", models.CharField(max_length=100, verbose_name="Направление")),
                ("course", models.PositiveSmallIntegerField(verbose_name="Курс")),
                ("code", models.CharField(max_length=50, verbose_name="Код группы")),
                (
                    "subgroup",
                    models.CharField(
                        blank=True, default="", max_length=50, verbose_name="Код подгруппы"
                    ),
                ),
                ("size", models.PositiveSmallIntegerField(verbose_name="Численность")),
            ],
            options={
                "verbose_name": "Группа",
                "verbose_name_plural": "Группы",
                "db_table": '"sources"."study_group"',
                "ordering": ["direction", "course", "code"],
            },
        ),
        migrations.CreateModel(
            name="StudyPlanRow",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("subject", models.CharField(max_length=300, verbose_name="Предмет")),
                ("direction", models.CharField(max_length=100, verbose_name="Направление")),
                ("course", models.PositiveSmallIntegerField(verbose_name="Курс")),
                ("lesson_type", models.CharField(max_length=100, verbose_name="Вид занятия")),
                ("audience", models.CharField(max_length=300, verbose_name="Для кого")),
                ("hours", models.PositiveSmallIntegerField(verbose_name="Часы")),
                (
                    "room_requirement",
                    models.CharField(
                        blank=True,
                        default="",
                        max_length=200,
                        verbose_name="Требования к аудитории",
                    ),
                ),
            ],
            options={
                "verbose_name": "Строка учебного плана",
                "verbose_name_plural": "Учебный план",
                "db_table": '"sources"."study_plan_row"',
            },
        ),
        migrations.CreateModel(
            name="TeacherWorkload",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("subject", models.CharField(max_length=300, verbose_name="Предмет")),
                (
                    "teacher_code",
                    models.CharField(max_length=50, verbose_name="Код преподавателя"),
                ),
                ("teacher_name", models.CharField(max_length=200, verbose_name="Преподаватель")),
                ("lecture_hours", models.PositiveSmallIntegerField(verbose_name="Лекции, часы")),
                ("seminar_hours", models.PositiveSmallIntegerField(verbose_name="Семинары, часы")),
                ("restrictions", models.TextField(blank=True, default="", verbose_name="Ограничения")),
                ("direction", models.CharField(max_length=100, verbose_name="Направление")),
                ("course", models.PositiveSmallIntegerField(verbose_name="Курс")),
            ],
            options={
                "verbose_name": "Нагрузка преподавателя",
                "verbose_name_plural": "Нагрузка",
                "db_table": '"sources"."teacher_workload"',
            },
        ),
    ]
