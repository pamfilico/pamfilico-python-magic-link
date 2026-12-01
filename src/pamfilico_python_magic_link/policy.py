"""Gate policies: may this address get a link? Each returns an ``Outcome`` to refuse, or ``None`` to allow.

Combine them with ``first(...)``: the first refusal wins.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Iterable, Optional

from .outcome import Outcome, Status


@dataclass
class GateContext:
    email: str
    ip: str | None = None
    locale: str | None = None
    _exists: Callable[[str], bool] | None = field(default=None, repr=False)
    _cached: bool | None = field(default=None, repr=False)

    @property
    def domain(self) -> str:
        return self.email.rsplit("@", 1)[-1]

    @property
    def account_exists(self) -> bool:
        """Asked at most once, and only if a policy needs it."""
        if self._cached is None:
            if self._exists is None:
                raise RuntimeError("this policy needs a `directory` on MagicLink")
            self._cached = bool(self._exists(self.email))
        return self._cached


Policy = Callable[[GateContext], Optional[Outcome]]


def open_signup() -> Policy:
    """Anyone may ask; the adapter creates the account when the link is redeemed."""
    return lambda ctx: None


def require_account(contact_url: str | None = None, *, closed_message: str | None = None,
                    contact_message: str | None = None) -> Policy:
    """Existing accounts only. Unknown addresses get CONTACT (with ``contact_url``) or CLOSED."""

    def policy(ctx: GateContext) -> Outcome | None:
        if ctx.account_exists:
            return None
        if contact_url:
            return Outcome.of(Status.CONTACT, contact_message, redirect=contact_url)
        return Outcome.of(Status.CLOSED, closed_message)

    return policy


def locked(enabled: bool | Callable[[], bool] = True, message: str | None = None) -> Policy:
    """Refuse everyone while ``enabled`` (a bool, or a callable read on every request)."""

    def policy(ctx: GateContext) -> Outcome | None:
        on = enabled() if callable(enabled) else enabled
        return Outcome.of(Status.LOCKED, message) if on else None

    return policy


def allowlist(domains: Iterable[str], message: str | None = None) -> Policy:
    allowed = {d.lower().lstrip("@") for d in domains}

    def policy(ctx: GateContext) -> Outcome | None:
        return None if ctx.domain in allowed else Outcome.of(Status.CLOSED, message)

    return policy


def blocked_domains(domains: Iterable[str], message: str | None = None) -> Policy:
    blocked = {d.lower().lstrip("@") for d in domains}

    def policy(ctx: GateContext) -> Outcome | None:
        return Outcome.of(Status.INVALID, message) if ctx.domain in blocked else None

    return policy


def first(*policies: Policy) -> Policy:
    """Run ``policies`` in order; the first refusal wins, else allow."""

    def policy(ctx: GateContext) -> Outcome | None:
        for p in policies:
            outcome = p(ctx)
            if outcome is not None:
                return outcome
        return None

    return policy
