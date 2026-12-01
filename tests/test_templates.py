import json
import socket

from pamfilico_python_magic_link import DefaultTemplate, FrontendTemplate, Template
from pamfilico_python_magic_link.templates import resolve

GOOD = {"subject": "Sign in to Acme", "html": '<a href="{{url}}">Sign in</a> {{email}}', "text": "Go: {{url}}"}


class Fetch:
    def __init__(self, status=200, body=None, exc=None):
        self.status, self.body, self.exc = status, body, exc
        self.calls = []

    def __call__(self, url, headers, timeout, max_bytes):
        self.calls.append((url, headers, timeout))
        if self.exc:
            raise self.exc
        return self.status, self.body if isinstance(self.body, bytes) else json.dumps(self.body).encode()


def test_default_template_is_valid_and_renders():
    t = DefaultTemplate("Acme").get(None)
    assert t.is_valid()
    r = t.render({"url": "https://a.test/cb?token=x&email=y", "host": "a.test", "email": "y@a.test",
                  "expires_minutes": 30})
    assert "https://a.test/cb?token=x&amp;email=y" in r.html
    assert "https://a.test/cb?token=x&email=y" in r.text and "{{" not in r.html + r.text


def test_render_escapes_html_only():
    r = Template("Hi {{email}}", "<b>{{email}}</b>", "{{email}} {{url}}").render({"email": "<x>@a.test", "url": "u"})
    assert r.html == "<b>&lt;x&gt;@a.test</b>" and r.subject == "Hi <x>@a.test"


def test_frontend_template_with_secret_locale_and_cache():
    fetch = Fetch(body=GOOD)
    t = {"now": 0.0}
    src = FrontendTemplate("http://web:3000/api/email-templates/sign-in", secret="s3", fetch=fetch,
                           clock=lambda: t["now"], cache_ttl=60)
    assert src.get("el").subject == "Sign in to Acme"
    url, headers, _ = fetch.calls[0]
    assert url.endswith("?locale=el") and headers["X-Internal-Secret"] == "s3"
    src.get("el")
    assert len(fetch.calls) == 1          # cached
    t["now"] = 61
    src.get("el")
    assert len(fetch.calls) == 2          # expired


def test_frontend_failures_fall_back_to_default():
    cases = [Fetch(status=500, body=GOOD), Fetch(exc=socket.timeout()), Fetch(body=b"not json"),
             Fetch(body={**GOOD, "text": "no placeholder"}), Fetch(body={"subject": ""}),
             Fetch(body=b"x" * 300_000)]
    for fetch in cases:
        src = FrontendTemplate("http://web/t", fetch=fetch)
        assert src.get(None) is None
        assert resolve([src, DefaultTemplate("Acme")], None).subject == "Sign in to Acme"
