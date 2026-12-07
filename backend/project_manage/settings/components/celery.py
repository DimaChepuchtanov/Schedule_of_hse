from celery import Celery

from project_manage.settings.config import Config


CELERY = Celery("generate_schedule")
CELERY.config_from_object(Config, namespace="CELERY")
CELERY.autodiscover_tasks("generation")


__all__ = ["CELERY"]