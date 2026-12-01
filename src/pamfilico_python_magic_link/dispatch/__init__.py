"""How the API hands the send to the app's own queue. The package never runs a worker.

A payload is ``{email, callback_path, locale, request_id}``: no token, no link, no credentials.
"""

from __future__ import annotations

import json
from typing import Callable, Protocol


class Dispatcher(Protocol):
    def dispatch(self, task_name: str, payload: dict) -> None: ...


def registry_envelope(task_name: str, payload: dict) -> dict:
    """The in-repo ``app/events`` registry shape (``publish_event``: RPUSH ``{task_name, kwargs, retry: [], status}``; the worker appends each failure to ``retry``)."""
    return {"task_name": task_name, "kwargs": payload, "retry": [], "status": "pending"}


def typed_envelope(task_name: str, payload: dict) -> dict:
    """The ``{type, …payload}`` shape (workers that dispatch on a ``type`` field)."""
    return {"type": task_name, **payload}


class RedisListDispatcher:
    """RPUSH a JSON envelope onto ``queue``: for apps whose worker BLPOPs a Redis list."""

    def __init__(self, redis, queue: str, envelope: Callable[[str, dict], dict] = registry_envelope):
        self._redis = redis
        self._queue = queue
        self._envelope = envelope

    def dispatch(self, task_name: str, payload: dict) -> None:
        self._redis.rpush(self._queue, json.dumps(self._envelope(task_name, payload)))


class PubsubDispatcher:
    """``pamfilico_python_pubsub.publish_event`` (configured by its own env, e.g. ``QUEUE_NAME``)."""

    def __init__(self, publish: Callable | None = None):
        if publish is None:
            from pamfilico_python_pubsub import publish_event as publish
        self._publish = publish

    def dispatch(self, task_name: str, payload: dict) -> None:
        self._publish(task_name, **payload)


class CallableDispatcher:
    """Any function ``f(task_name, payload)``: Celery, RQ, pamfilico-jobs, a test spy."""

    def __init__(self, fn: Callable[[str, dict], None]):
        self._fn = fn

    def dispatch(self, task_name: str, payload: dict) -> None:
        self._fn(task_name, payload)


class InlineDispatcher:
    """No queue: deliver at once in the request (development and tests only)."""

    def __init__(self):
        self.magic_link = None    # set by MagicLink

    def dispatch(self, task_name: str, payload: dict) -> None:
        self.magic_link.deliver(payload)


__all__ = ["Dispatcher", "RedisListDispatcher", "PubsubDispatcher", "CallableDispatcher", "InlineDispatcher",
           "registry_envelope", "typed_envelope"]
