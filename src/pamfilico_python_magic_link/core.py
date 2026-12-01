"""``MagicLink``: ``request()`` in the API process, ``deliver()`` in the worker.

request(email)  validate → rate-limit → gate → enqueue {email, callback_path, locale, request_id} → Outcome
deliver(payload) new token → store its NextAuth hash → template → send          (worker only)

The token is created in the worker, so it is never in the queue, never in the API process, and the
link goes to NextAuth's own email callback, which redeems it through the app's unchanged adapter.
"""

from __future__ import annotations

import logging
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Callable, Sequence
from urllib.parse import urlencode, urlsplit

from .dispatch import Dispatcher, InlineDispatcher
from .mailers import Mailer, Message
from .outcome import DEFAULT_MESSAGES, Outcome, Status
from .policy import GateContext, Policy, open_signup
from .ratelimit import RateLimiter
from .stores import TokenStore, UserDirectory
from .templates import TemplateSource, resolve
from .tokens import new_token, nextauth_hash

log = logging.getLogger("pamfilico_python_magic_link")

_EMAIL = re.compile(r"^[^@\s<>\"',;]+@[^@\s<>\"',;]+\.[^@\s<>\"',;]+$")
TASK_NAME = "auth.magic_link.send"


def normalize_email(raw: str | None) -> str | None:
    """Trimmed, lower-cased (as NextAuth's Email provider does), or None if it isn't one address."""
    if not isinstance(raw, str):
        return None
    email = raw.strip().lower()
    if len(email) > 254 or not _EMAIL.match(email):
        return None
    return email


def safe_callback_path(raw: str | None, allowed_origin: str | None = None) -> str:
    """Only a path on our own origin survives; anything else is ``/`` (no open redirect).

    Accepts ``/dash?x=1`` and, when ``allowed_origin`` matches, ``https://app.example.com/dash``.
    """
    if not raw or not isinstance(raw, str) or "\\" in raw or any(ord(c) < 32 for c in raw):
        return "/"
    if raw.startswith("/") and not raw.startswith("//"):
        return raw
    if allowed_origin:
        parts, origin = urlsplit(raw), urlsplit(allowed_origin)
        if (parts.scheme, parts.netloc) == (origin.scheme, origin.netloc) and parts.scheme in ("http", "https"):
            return (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    return "/"


class _MemoryClaims:
    def __init__(self):
        self._ids: set[str] = set()

    def claim(self, request_id: str) -> bool:
        if request_id in self._ids:
            return False
        self._ids.add(request_id)
        return True

    def release(self, request_id: str) -> None:
        self._ids.discard(request_id)


class _RedisClaims:
    def __init__(self, redis, ttl: int = 86400, prefix: str = "magiclink:sent:"):
        self._redis, self._ttl, self._prefix = redis, ttl, prefix

    def claim(self, request_id: str) -> bool:
        return bool(self._redis.set(self._prefix + request_id, "1", nx=True, ex=self._ttl))

    def release(self, request_id: str) -> None:
        self._redis.delete(self._prefix + request_id)


class MagicLink:
    """One per app. Build it from the app's own settings; the package reads no environment variables.

    Args:
        secret: the Email provider's ``secret`` on the frontend (``MAGIC_LINK_SECRET``), not NEXTAUTH_SECRET.
        nextauth_url: the site NextAuth runs on (``NEXTAUTH_URL``), e.g. ``https://app.example.com``.
        store: where the token hash goes (the adapter's ``user_verification_token``).
        dispatcher: the app's queue (``RedisListDispatcher``, ``PubsubDispatcher``, …).
        templates: tried in order; end with ``DefaultTemplate``.
        mailer / sender: used by ``deliver`` (worker) only. ``sender`` is a constant, e.g. ``noreply@x``.
        policy: who may get a link (default: anyone).
        directory: account lookup for ``require_account``.
        ratelimit: per email and per IP (``rate_per_email`` / ``rate_per_ip`` rules).
        uniform: answer SENT to refused addresses too (and send nothing), so no response reveals
            whether an account exists. Off by default: the form shows locked / closed / contact.
        max_age: link lifetime; set the frontend provider's ``maxAge`` to the same value.
        idempotency_redis: dedupe ``deliver`` retries per request (memory if omitted).
    """

    def __init__(self, *, secret: str, nextauth_url: str, store: TokenStore, dispatcher: Dispatcher,
                 templates: Sequence[TemplateSource], sender: str, mailer: Mailer | None = None,
                 policy: Policy | None = None, directory: UserDirectory | None = None,
                 ratelimit: RateLimiter | None = None, rate_per_email: str = "3/15m", rate_per_ip: str = "20/h",
                 uniform: bool = False, max_age: timedelta = timedelta(minutes=30),
                 auth_path: str = "/api/auth", provider_id: str = "email", task_name: str = TASK_NAME,
                 idempotency_redis=None, clock: Callable[[], datetime] | None = None,
                 messages: dict[Status, str] | None = None):
        if not secret:
            raise ValueError("secret is required (the Email provider's `secret` on the frontend)")
        if not nextauth_url.startswith(("http://", "https://")):
            raise ValueError("nextauth_url must be an absolute http(s) URL")
        if not templates:
            raise ValueError("at least one template source is required (end with DefaultTemplate)")
        self.secret = secret
        self.nextauth_url = nextauth_url.rstrip("/")
        self.store = store
        self.dispatcher = dispatcher
        self.templates = list(templates)
        self.sender = sender
        self.mailer = mailer
        self.policy = policy or open_signup()
        self.directory = directory
        self.ratelimit = ratelimit
        self.rate_per_email = rate_per_email
        self.rate_per_ip = rate_per_ip
        self.uniform = uniform
        self.max_age = max_age
        self.auth_path = "/" + auth_path.strip("/")
        self.provider_id = provider_id
        self.task_name = task_name
        self._claims = _RedisClaims(idempotency_redis) if idempotency_redis is not None else _MemoryClaims()
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._messages = messages or {}
        if isinstance(dispatcher, InlineDispatcher):
            dispatcher.magic_link = self

    # ── API process ─────────────────────────────────────────────────────────────────────────────
    def _outcome(self, status: Status, **kw) -> Outcome:
        return Outcome.of(status, self._messages.get(status), **kw)

    def request(self, email: str | None, callback_url: str | None = None, *, ip: str | None = None,
                locale: str | None = None) -> Outcome:
        address = normalize_email(email)
        if address is None:
            return self._outcome(Status.INVALID)

        if self.ratelimit is not None:
            for key, rule in ((f"email:{address}", self.rate_per_email), (f"ip:{ip}", self.rate_per_ip)):
                if key == "ip:None":
                    continue
                wait = self.ratelimit.hit(key, rule)
                if wait is not None:
                    return self._outcome(Status.THROTTLED, retry_after=wait)

        ctx = GateContext(address, ip=ip, locale=locale,
                          _exists=self.directory.exists if self.directory is not None else None)
        refusal = self.policy(ctx)
        if refusal is not None:
            log.info("magic link refused: %s (%s)", refusal.status.value, ctx.domain)
            if self.uniform and refusal.status in (Status.CLOSED, Status.CONTACT):
                return self._outcome(Status.SENT)
            override = self._messages.get(refusal.status)
            if override and refusal.ui_message == DEFAULT_MESSAGES[refusal.status]:
                # the policy kept the default wording; the app's `messages` replaces it
                return Outcome(refusal.status, override, refusal.redirect, refusal.retry_after)
            return refusal

        self.dispatcher.dispatch(self.task_name, {
            "email": address,
            "callback_path": safe_callback_path(callback_url, self.nextauth_url),
            "locale": locale,
            "request_id": uuid.uuid4().hex,
        })
        return self._outcome(Status.SENT)

    # ── worker ──────────────────────────────────────────────────────────────────────────────────
    def link(self, email: str, token: str, callback_path: str = "/") -> str:
        """NextAuth v4's own link shape: ``{url}/callback/{provider}?callbackUrl&token&email``."""
        params = urlencode({"callbackUrl": self.nextauth_url + safe_callback_path(callback_path),
                            "token": token, "email": email})
        return f"{self.nextauth_url}{self.auth_path}/callback/{self.provider_id}?{params}"

    def deliver(self, payload: dict) -> bool:
        """Issue, store and send. → False if this ``request_id`` was already sent (a queue retry)."""
        if self.mailer is None:
            raise RuntimeError("deliver() needs a mailer: build MagicLink with mailer=… in the worker")
        email = normalize_email(payload.get("email"))
        if email is None:
            raise ValueError("payload has no valid email")
        request_id = str(payload.get("request_id") or uuid.uuid4().hex)
        if not self._claims.claim(request_id):
            log.info("magic link %s already sent; skipping retry", request_id)
            return False
        try:
            token = new_token()
            expires = self._clock() + self.max_age
            self.store.replace(email, nextauth_hash(token, self.secret), expires)
            url = self.link(email, token, payload.get("callback_path") or "/")
            template = resolve(self.templates, payload.get("locale")).render({
                "url": url,
                "host": urlsplit(self.nextauth_url).netloc,
                "email": email,
                "expires_minutes": int(self.max_age.total_seconds() // 60),
            })
            self.mailer.send(Message(to=email, sender=self.sender, subject=template.subject,
                                     html=template.html, text=template.text))
        except Exception:
            self._claims.release(request_id)   # let the queue's retry try again
            raise
        log.info("magic link sent (%s)", email.rsplit("@", 1)[-1])
        return True

    def handle(self, **payload) -> bool:
        """The worker handler body: ``@handler(ml.task_name) def send(**kw): ml.handle(**kw)``."""
        return self.deliver(payload)

    def register(self, handler_decorator: Callable[[str], Callable]) -> Callable:
        """Register ``handle`` with the app's registry: ``ml.register(handler)``."""
        return handler_decorator(self.task_name)(self.handle)
