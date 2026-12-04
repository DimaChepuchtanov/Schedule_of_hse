import os
from pathlib import Path
from typing import Any, Final

WORD_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = Path(__file__).resolve().parents[3]

TEMPLATES: Final[tuple[dict[str, Any]]] = (
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [
            WORD_DIR / "templates",
            PROJECT_ROOT / "frontend",
        ],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
)

BACKEND_DIR = Path(__file__).resolve().parents[3]

STATIC_URL = "/static/"
STATIC_ROOT = BACKEND_DIR / "staticfiles"
STATICFILES_DIRS = []

MEDIA_URL = "/media/"
MEDIA_ROOT = Path(os.environ.get("DJANGO_MEDIA_ROOT") or BACKEND_DIR.parent / "media")
