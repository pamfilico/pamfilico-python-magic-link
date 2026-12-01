"""FastAPI: ``include_magic_link(app, ml)`` → ``POST /api/v1/auth/magic-link`` (same envelope as Flask)."""

from __future__ import annotations

from typing import Callable, Optional

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from .core import MagicLink

DEFAULT_PREFIX = "/api/v1/auth/magic-link"


class MagicLinkRequest(BaseModel):
    email: Optional[str] = None
    callbackUrl: Optional[str] = None
    locale: Optional[str] = None


def _client_ip(req: Request, trust_proxy: bool) -> str | None:
    if trust_proxy:
        forwarded = req.headers.get("x-forwarded-for", "")
        if forwarded:
            return forwarded.split(",")[0].strip() or None
    return req.client.host if req.client else None


def magic_link_router(ml: MagicLink, *, prefix: str = DEFAULT_PREFIX, trust_proxy: bool = True,
                      client_ip: Callable[[Request], str | None] | None = None) -> APIRouter:
    router = APIRouter(prefix=prefix, tags=["auth"])

    # A plain `def`: request() touches the database and Redis, so FastAPI runs it in its threadpool.
    @router.post("", summary="Request a magic sign-in link")
    def request_link(body: MagicLinkRequest, req: Request) -> JSONResponse:
        outcome = ml.request(body.email, body.callbackUrl,
                             ip=client_ip(req) if client_ip else _client_ip(req, trust_proxy),
                             locale=body.locale)
        headers = {"Retry-After": str(outcome.retry_after)} if outcome.retry_after is not None else None
        return JSONResponse(outcome.to_envelope(), status_code=outcome.http_status, headers=headers)

    return router


def include_magic_link(app, ml: MagicLink, **kwargs) -> APIRouter:
    """``app`` is a ``FastAPI`` or an ``APIRouter``."""
    router = magic_link_router(ml, **kwargs)
    app.include_router(router)
    return router


__all__ = ["include_magic_link", "magic_link_router", "MagicLinkRequest", "DEFAULT_PREFIX"]
