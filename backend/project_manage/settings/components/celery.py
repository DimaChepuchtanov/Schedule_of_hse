from urllib.parse import quote

from celery import Celery

from project_manage.settings.config import Config

_password = quote(Config.REDIS_PASSWORD, safe="")
_auth = f":{_password}@" if _password else ""
_broker = f"redis://{_auth}redis-broker:6379"


CELERY = Celery("generate_schedule")
CELERY.config_from_object("django.conf:settings", namespace="CELERY")
CELERY.autodiscover_tasks(["generation"])

CELERY_BROKER_URL = Config.CELERY_BROKER_URL or f"{_broker}/0"
CELERY_RESULT_BACKEND = Config.CELERY_RESULT_BACKEND or f"{_broker}/1"
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_RESULT_EXPIRES = 3600


__all__ = [
    "CELERY",
    "CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP",
    "CELERY_BROKER_URL",
    "CELERY_RESULT_BACKEND",
    "CELERY_RESULT_EXPIRES",
]
