from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from pamfilico_python_magic_link import (CallableDispatcher, DefaultTemplate, MagicLink, MemoryDirectory, MemoryMailer,
                                  MemoryTokenStore, require_account)

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
SECRET = "provider-secret"


class Spy:
    def __init__(self):
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, task_name, payload):
        self.calls.append((task_name, payload))


@pytest.fixture
def parts():
    return {
        "store": MemoryTokenStore(),
        "mailer": MemoryMailer(),
        "spy": Spy(),
        "directory": MemoryDirectory({"known@example.com"}),
    }


@pytest.fixture
def make_ml(parts):
    def make(**overrides):
        kw = dict(
            secret=SECRET,
            nextauth_url="https://app.example.com",
            store=parts["store"],
            dispatcher=CallableDispatcher(parts["spy"]),
            templates=[DefaultTemplate("Example")],
            sender="noreply@example.com",
            mailer=parts["mailer"],
            policy=require_account(contact_url="https://app.example.com/contact"),
            directory=parts["directory"],
            max_age=timedelta(minutes=30),
            clock=lambda: NOW,
        )
        kw.update(overrides)
        return MagicLink(**kw)

    return make
