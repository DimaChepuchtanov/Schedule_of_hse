from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="GenerationSettings",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                (
                    "model_key",
                    models.CharField(
                        blank=True, default="", max_length=200, verbose_name="Модель правок"
                    ),
                ),
            ],
            options={
                "verbose_name": "Настройки генерации",
                "verbose_name_plural": "Настройки генерации",
                "db_table": '"schedule"."generation_settings"',
            },
        ),
    ]
