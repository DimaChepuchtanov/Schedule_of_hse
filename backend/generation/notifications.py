from uuid import UUID

from celery import states
from django.conf import settings
from django.core.signing import TimestampSigner
from redis.asyncio import Redis
from redis.exceptions import ConnectionError


def notification_ticket(task_id: str, user_id: UUID) -> str:
    return TimestampSigner(salt=f"generation-result:{user_id}").sign(task_id)


def notification_task_id(ticket: str, user_id: UUID) -> str:
    return TimestampSigner(salt=f"generation-result:{user_id}").unsign(
        ticket, max_age=settings.CELERY_RESULT_EXPIRES
    )


async def wait_for_result(task_id: str) -> str:
    backend = settings.CELERY.backend
    key = backend.get_key_for_task(task_id)
    async with (
        Redis.from_url(settings.CELERY_RESULT_BACKEND, socket_connect_timeout=3) as client,
        client.pubsub() as subscription,
    ):
        await subscription.subscribe(key)
        async for message in subscription.listen():
            if message["type"] == "subscribe":
                # Read after Redis confirms the subscription to cover completion during connection.
                payload = await client.get(key)
            elif message["type"] == "message":
                payload = message["data"]
            else:
                continue

            status = backend.decode(payload)["status"] if payload else states.PENDING
            if status == states.SUCCESS:
                return "succeeded"
            if status in {states.FAILURE, states.REVOKED}:
                return "failed"

    raise ConnectionError("The generation result subscription closed.")
