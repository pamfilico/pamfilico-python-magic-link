"""The sign-in email: from the frontend's React Email route, else a built-in default.

The frontend renders its template with PLACEHOLDERS (``{{url}}``, ``{{host}}``, ``{{email}}``,
``{{expires_minutes}}``) and never sees a live link; the backend fills them in here. That keeps the
rendered template cacheable and a compromised frontend unable to harvest links.
"""

from __future__ import annotations

import html as _html
import json
import logging
import threading
import time
import urllib.request
from dataclasses import dataclass
from typing import Callable, Protocol

log = logging.getLogger("pamfilico_python_magic_link")

PLACEHOLDERS = ("url", "host", "email", "expires_minutes")


@dataclass(frozen=True)
class Template:
    subject: str
    html: str
    text: str

    def is_valid(self) -> bool:
        return bool(self.subject.strip()) and "{{url}}" in self.html and "{{url}}" in self.text

    def render(self, values: dict) -> "Template":
        """Fill placeholders. HTML gets escaped values; subject and text get them as they are."""

        def fill(s: str, escape: bool) -> str:
            for k in PLACEHOLDERS:
                v = str(values.get(k, ""))
                s = s.replace("{{" + k + "}}", _html.escape(v, quote=True) if escape else v)
            return s

        return Template(fill(self.subject, False), fill(self.html, True), fill(self.text, False))


class TemplateSource(Protocol):
    def get(self, locale: str | None) -> Template | None:
        """A template with placeholders, or None to let the next source try."""


class DefaultTemplate:
    """Plain, accessible, no external assets. Used when the frontend can't serve one."""

    def __init__(self, product: str, *, subject: str | None = None):
        self.product = product
        self.subject = subject or f"Sign in to {product}"

    def get(self, locale: str | None) -> Template:
        p = _html.escape(self.product)
        body = f"""<!doctype html>
<html><body style="margin:0;padding:24px;background:#f6f7f9;font-family:-apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;color:#111">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0"><tr><td align="center">
<table role="presentation" width="480" cellspacing="0" cellpadding="0" style="max-width:480px;background:#fff;border-radius:8px;padding:32px">
<tr><td>
<h1 style="font-size:20px;margin:0 0 16px">Sign in to {p}</h1>
<p style="margin:0 0 24px;line-height:1.5">Click the button to sign in as <strong>{{{{email}}}}</strong>. The link works once and expires in {{{{expires_minutes}}}} minutes.</p>
<p style="margin:0 0 24px"><a href="{{{{url}}}}" style="display:inline-block;background:#111;color:#fff;text-decoration:none;padding:12px 20px;border-radius:6px;font-weight:600">Sign in</a></p>
<p style="margin:0 0 8px;font-size:13px;color:#555">Or paste this link into your browser:</p>
<p style="margin:0 0 24px;font-size:13px;word-break:break-all"><a href="{{{{url}}}}" style="color:#555">{{{{url}}}}</a></p>
<p style="margin:0;font-size:13px;color:#777">If you did not ask to sign in to {{{{host}}}}, ignore this email.</p>
</td></tr></table></td></tr></table>
</body></html>"""
        text = (f"Sign in to {self.product}\n\n"
                "Open this link to sign in as {{email}} (works once, expires in {{expires_minutes}} minutes):\n\n"
                "{{url}}\n\n"
                "If you did not ask to sign in to {{host}}, ignore this email.\n")
        return Template(self.subject, body, text)


def _urllib_fetch(url: str, headers: dict, timeout: float, max_bytes: int) -> tuple[int, bytes]:
    req = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (internal URL from config)
        return resp.status, resp.read(max_bytes + 1)


class FrontendTemplate:
    """GET ``url`` (+ ``?locale=``) → JSON ``{subject, html, text}`` with placeholders.

    Sent with ``header: secret`` when ``secret`` is set; block the route at the edge so only the
    worker reaches it. Any failure (status, timeout, bad JSON, missing ``{{url}}``, too big) → None,
    and the next source (normally ``DefaultTemplate``) is used.
    """

    def __init__(self, url: str, *, secret: str | None = None, header: str = "X-Internal-Secret",
                 timeout: float = 3.0, cache_ttl: float = 600, max_bytes: int = 256 * 1024,
                 fetch: Callable[[str, dict, float, int], tuple[int, bytes]] | None = None,
                 clock: Callable[[], float] = time.monotonic):
        self.url = url
        self._headers = {"Accept": "application/json", **({header: secret} if secret else {})}
        self._timeout = timeout
        self._ttl = cache_ttl
        self._max = max_bytes
        self._fetch = fetch or _urllib_fetch
        self._clock = clock
        self._cache: dict[str, tuple[float, Template]] = {}
        self._lock = threading.Lock()

    def get(self, locale: str | None) -> Template | None:
        key = locale or ""
        now = self._clock()
        with self._lock:
            hit = self._cache.get(key)
            if hit and now - hit[0] < self._ttl:
                return hit[1]
        url = self.url + (("&" if "?" in self.url else "?") + f"locale={locale}" if locale else "")
        try:
            status, body = self._fetch(url, self._headers, self._timeout, self._max)
            if status != 200 or len(body) > self._max:
                log.warning("frontend template %s: status %s, %d bytes; using fallback", url, status, len(body))
                return None
            data = json.loads(body)
            template = Template(str(data.get("subject", "")), str(data.get("html", "")), str(data.get("text", "")))
        except Exception as exc:  # network, JSON, anything: never block sign-in on the frontend
            log.warning("frontend template %s failed (%s); using fallback", url, type(exc).__name__)
            return None
        if not template.is_valid():
            log.warning("frontend template %s has no {{url}} in html and text; using fallback", url)
            return None
        with self._lock:
            self._cache[key] = (now, template)
        return template


def resolve(sources, locale: str | None) -> Template:
    for source in sources:
        template = source.get(locale)
        if template is not None and template.is_valid():
            return template
    raise RuntimeError("no template source returned a template (add DefaultTemplate last)")


__all__ = ["Template", "TemplateSource", "DefaultTemplate", "FrontendTemplate", "resolve", "PLACEHOLDERS"]
