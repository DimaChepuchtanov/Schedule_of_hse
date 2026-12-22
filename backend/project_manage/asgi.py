"""Django HTTP and timetable generation WebSockets."""

import os

from channels.auth import AuthMiddlewareStack
from channels.routing import ProtocolTypeRouter, URLRouter
from channels.security.websocket import AllowedHostsOriginValidator
from django.core.asgi import get_asgi_application
from django.urls import path

from generation.consumers import GenerationResultConsumer

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "project_manage.settings.prod")

application = ProtocolTypeRouter(
    {
        "http": get_asgi_application(),
        "websocket": AllowedHostsOriginValidator(
            AuthMiddlewareStack(
                URLRouter([path("ws/generation/", GenerationResultConsumer.as_asgi())])
            )
        ),
    }
)
