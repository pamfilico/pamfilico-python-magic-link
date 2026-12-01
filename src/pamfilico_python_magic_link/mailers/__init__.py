"""Sending. Only the WORKER builds a mailer; the API process never needs SMTP credentials."""

from __future__ import annotations

import logging
import smtplib
import ssl
from dataclasses import dataclass, field
from email.message import EmailMessage
from typing import Protocol

log = logging.getLogger("pamfilico_python_magic_link")

AUTO_HEADERS = {"Auto-Submitted": "auto-generated", "X-Auto-Response-Suppress": "All"}


@dataclass(frozen=True)
class Message:
    to: str
    sender: str
    subject: str
    html: str
    text: str
    headers: dict = field(default_factory=dict)

    def to_email(self) -> EmailMessage:
        msg = EmailMessage()
        msg["From"] = self.sender
        msg["To"] = self.to
        msg["Subject"] = self.subject
        for k, v in {**AUTO_HEADERS, **self.headers}.items():
            msg[k] = v
        msg.set_content(self.text)
        msg.add_alternative(self.html, subtype="html")
        return msg


class Mailer(Protocol):
    def send(self, message: Message) -> None: ...


@dataclass(frozen=True)
class SmtpConfig:
    host: str
    port: int = 587
    user: str | None = None
    password: str | None = field(default=None, repr=False)
    starttls: bool = True        # STARTTLS on a plain port (587, 2525)
    ssl: bool = False            # implicit TLS (465)
    verify: bool = True          # verify the server certificate; never turn off in production
    timeout: float = 20.0


class SmtpMailer:
    def __init__(self, config: SmtpConfig, *, smtp_factory=None, smtp_ssl_factory=None):
        self.config = config
        self._smtp = smtp_factory or smtplib.SMTP
        self._smtp_ssl = smtp_ssl_factory or smtplib.SMTP_SSL

    def _context(self) -> ssl.SSLContext:
        ctx = ssl.create_default_context()
        if not self.config.verify:
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
        return ctx

    def send(self, message: Message) -> None:
        c = self.config
        if c.ssl:
            conn = self._smtp_ssl(c.host, c.port, timeout=c.timeout, context=self._context())
        else:
            conn = self._smtp(c.host, c.port, timeout=c.timeout)
        try:
            if c.starttls and not c.ssl:
                conn.starttls(context=self._context())
            if c.user:
                conn.login(c.user, c.password or "")
            conn.send_message(message.to_email())
        finally:
            try:
                conn.quit()
            except Exception:  # the message is already accepted or the error is already raised
                pass


class MemoryMailer:
    """Collects messages (tests)."""

    def __init__(self):
        self.sent: list[Message] = []

    def send(self, message: Message) -> None:
        self.sent.append(message)


class ConsoleMailer:
    """Logs the message INCLUDING the link: local development only."""

    def send(self, message: Message) -> None:
        log.warning("[dev mail] to=%s subject=%s\n%s", message.to, message.subject, message.text)


__all__ = ["Message", "Mailer", "SmtpConfig", "SmtpMailer", "MemoryMailer", "ConsoleMailer", "AUTO_HEADERS"]
