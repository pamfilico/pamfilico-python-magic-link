"""Flask (2.2 and 3.x): ``init_magic_link(app, ml)`` → ``POST /api/v1/auth/magic-link``."""

from __future__ import annotations

from typing import Callable

from flask import Blueprint, Flask, jsonify, request

from .core import MagicLink

DEFAULT_PREFIX = "/api/v1/auth/magic-link"


def _client_ip(trust_proxy: bool) -> str | None:
    if trust_proxy:
        forwarded = request.headers.get("X-Forwarded-For", "")
        if forwarded:
            return forwarded.split(",")[0].strip() or None
    return request.remote_addr


def init_magic_link(app: Flask, ml: MagicLink, *, url_prefix: str = DEFAULT_PREFIX, trust_proxy: bool = True,
                    name: str = "pamfilico_python_magic_link",
                    client_ip: Callable[[], str | None] | None = None) -> Blueprint:
    """Register the request route on ``app``. Body ``{email, callbackUrl?, locale?}`` (JSON or form).

    ``trust_proxy``: read the client IP from ``X-Forwarded-For`` (behind Caddy). Pass ``client_ip`` to
    take it from somewhere else.
    """
    bp = Blueprint(name, __name__, url_prefix=url_prefix)

    def request_link():
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            body = request.form.to_dict()
        outcome = ml.request(
            body.get("email"),
            body.get("callbackUrl") or body.get("callback_url"),
            ip=client_ip() if client_ip else _client_ip(trust_proxy),
            locale=body.get("locale"),
        )
        response = jsonify(outcome.to_envelope())
        response.status_code = outcome.http_status
        if outcome.retry_after is not None:
            response.headers["Retry-After"] = str(outcome.retry_after)
        return response

    bp.add_url_rule("", "request", request_link, methods=["POST"], strict_slashes=False)
    app.register_blueprint(bp)
    app.extensions["pamfilico_python_magic_link"] = ml
    return bp


__all__ = ["init_magic_link", "DEFAULT_PREFIX"]
