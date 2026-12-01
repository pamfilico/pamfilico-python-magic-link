"""What the sign-in form is told: one status, a message for people, maybe a redirect."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Status(str, Enum):
    SENT = "sent"            # allowed and queued
    LOCKED = "locked"        # sign-in paused (incident, maintenance)
    CLOSED = "closed"        # no account, and no new accounts are taken
    CONTACT = "contact"      # no account; sign-ups by request -> redirect to a contact page
    THROTTLED = "throttled"  # rate limit or cooldown
    INVALID = "invalid"      # not an email address, or a blocked domain


HTTP_STATUS = {
    Status.SENT: 200,
    Status.LOCKED: 200,
    Status.CLOSED: 200,
    Status.CONTACT: 200,
    Status.THROTTLED: 429,
    Status.INVALID: 400,
}

DEFAULT_MESSAGES = {
    Status.SENT: "Check your inbox: we sent you a sign-in link.",
    Status.LOCKED: "Sign-in is temporarily locked. Please try again later.",
    Status.CLOSED: "We are not accepting new sign-ups right now.",
    Status.CONTACT: "We don't have an account for that address yet. Leave us a message and we will set you up.",
    Status.THROTTLED: "Too many requests. Please try again in a few minutes.",
    Status.INVALID: "Please enter a valid email address.",
}


@dataclass(frozen=True)
class Outcome:
    status: Status
    ui_message: str
    redirect: str | None = None
    retry_after: int | None = None    # seconds, for THROTTLED

    @classmethod
    def of(cls, status: Status, ui_message: str | None = None, redirect: str | None = None,
           retry_after: int | None = None) -> "Outcome":
        return cls(status, ui_message or DEFAULT_MESSAGES[status], redirect, retry_after)

    @property
    def http_status(self) -> int:
        return HTTP_STATUS[self.status]

    @property
    def is_error(self) -> bool:
        return self.http_status >= 400

    def to_envelope(self) -> dict:
        """The flask-core envelope ``{error, ui_message, data}``: the same shape from Flask and FastAPI."""
        data: dict = {"status": self.status.value, "redirect": self.redirect}
        if self.retry_after is not None:
            data["retry_after"] = self.retry_after
        return {"error": self.is_error, "ui_message": self.ui_message, "data": data}
