import asyncio
import json
import logging
from contextlib import suppress
from importlib import import_module

from channels.auth import get_user
from channels.generic.websocket import AsyncWebsocketConsumer
from django.conf import settings
from django.core.signing import BadSignature

from .notifications import notification_task_id, wait_for_result

logger = logging.getLogger(__name__)


class GenerationResultConsumer(AsyncWebsocketConsumer):
    async def connect(self):
        self.subscription = None
        if not self.scope["user"].is_authenticated:
            await self.close(code=4401)
            return
        await self.accept()

    async def receive(self, text_data=None, bytes_data=None):
        if self.subscription is not None:
            return
        try:
            task_id = notification_task_id(text_data or "", self.scope["user"].pk)
        except BadSignature:
            await self.close(code=4403)
            return
        self.subscription = asyncio.create_task(self.send_result(task_id))

    async def disconnect(self, close_code):
        if self.subscription is not None:
            self.subscription.cancel()
            with suppress(asyncio.CancelledError):
                await self.subscription

    async def send_result(self, task_id: str):
        try:
            async with asyncio.timeout(settings.CELERY_RESULT_EXPIRES):
                status = await wait_for_result(task_id)

            # The session may have been closed while the worker was running.
            session_store = import_module(settings.SESSION_ENGINE).SessionStore
            session = session_store(session_key=self.scope["session"].session_key)
            current_user = await get_user({"session": session})
            if current_user.pk != self.scope["user"].pk:
                await self.close(code=4403)
                return
            await self.send(text_data=json.dumps({"status": status}))
        except TimeoutError:
            await self.close(code=4408)
        except OSError:
            return
        except Exception:
            logger.exception("Could not read the generation result for task %s.", task_id)
            await self.close(code=1011)
        else:
            await self.close()
