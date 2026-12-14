import os

from dotenv import load_dotenv

load_dotenv()


class Config:
    PG_USER = os.getenv("PG_USER", None)
    PG_PASSWORD = os.getenv("PG_PASSWORD", None)
    PG_HOST = os.getenv("PG_HOST", "localhost")
    PG_PORT = os.getenv("PG_PORT", 5432)
    PG_DATABASE = os.getenv("PG_DATABASE", None)

    SECRET_KEY = os.getenv("SECRET_KEY", None)
    DJANGO_ALLOWED_HOSTS = os.getenv("DJANGO_ALLOWED_HOSTS", None)
    DJANGO_CSRF_TRUSTED_ORIGINS = os.getenv("DJANGO_CSRF_TRUSTED_ORIGINS", None)
    OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "").strip()
    OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
    GIGACHAT_API_KEY = os.getenv("GIGACHAT_API_KEY", "").strip()
    GIGACHAT_SCOPE = os.getenv("GIGACHAT_SCOPE", "GIGACHAT_API_PERS").strip()
    GIGACHAT_CA_BUNDLE = os.getenv("GIGACHAT_CA_BUNDLE", "").strip()
    CURSOR_API_KEY = os.getenv("CURSOR_API_KEY", "").strip()
    GENERATION_MODEL = os.getenv("GENERATION_MODEL", "").strip()
    DJANGO_COOKIE_SECURE = os.getenv("DJANGO_COOKIE_SECURE", "0").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }

    REDIS_HOST = os.getenv("REDIS_HOST", "redis")
    REDIS_PORT = int(os.getenv("REDIS_PORT", "6379"))
    REDIS_DB = int(os.getenv("REDIS_DB", "0"))
    REDIS_PASSWORD = os.getenv("REDIS_PASSWORD", "")

    CELERY_BROKER_URL = os.getenv("CELERY_BROKER_URL")
    CELERY_RESULT_BACKEND = os.getenv("CELERY_RESULT_BACKEND")

    @classmethod
    def validate(cls) -> None:
        required_variables = {
            "PG_USER": cls.PG_USER,
            "PG_PASSWORD": cls.PG_PASSWORD,
            "PG_DATABASE": cls.PG_DATABASE,
        }

        missing_variables = [name for name, value in required_variables.items() if not value]

        if missing_variables:
            raise RuntimeError(
                "Не заданы обязательные переменные окружения: " + ", ".join(missing_variables)
            )


Config.validate()
