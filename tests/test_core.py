import json
from urllib.parse import parse_qs, urlsplit

import pytest

from conftest import NOW, SECRET
from pamfilico_python_magic_link import (InlineDispatcher, MemoryRateLimiter, Status, nextauth_hash, normalize_email,
                                  open_signup, safe_callback_path)


# ── request (API process) ──────────────────────────────────────────────────────────────────────

def test_known_address_is_queued_without_token_or_link(make_ml, parts):
    out = make_ml().request("  Known@Example.com ", "/dashboard", ip="198.51.100.1", locale="el")
    assert out.status is Status.SENT and out.http_status == 200
    [(task, payload)] = parts["spy"].calls
    assert task == "auth.magic_link.send"
    assert set(payload) == {"email", "callback_path", "locale", "request_id"}
    assert payload["email"] == "known@example.com" and payload["callback_path"] == "/dashboard"
    assert "token" not in json.dumps(payload) and "http" not in json.dumps(payload)
    assert parts["mailer"].sent == [] and parts["store"].rows == {}     # the API sends nothing itself


def test_unknown_address_is_sent_to_contact(make_ml, parts):
    out = make_ml().request("new@example.com")
    assert out.status is Status.CONTACT and out.redirect == "https://app.example.com/contact"
    assert parts["spy"].calls == []


def test_uniform_hides_the_refusal_and_sends_nothing(make_ml, parts):
    out = make_ml(uniform=True).request("new@example.com")
    assert out.status is Status.SENT and parts["spy"].calls == []


@pytest.mark.parametrize("raw", [None, "", "nope", "a@b", "a b@example.com", "a@example.com, b@example.com",
                                 "x" * 250 + "@example.com"])
def test_invalid_addresses(make_ml, raw):
    assert make_ml().request(raw).status is Status.INVALID


def test_throttled_per_email(make_ml):
    ml = make_ml(ratelimit=MemoryRateLimiter(), rate_per_email="2/15m")
    assert [ml.request("known@example.com").status for _ in range(2)] == [Status.SENT] * 2
    out = ml.request("known@example.com")
    assert out.status is Status.THROTTLED and out.http_status == 429 and out.retry_after > 0


def test_throttled_per_ip(make_ml):
    ml = make_ml(ratelimit=MemoryRateLimiter(), rate_per_ip="1/h", policy=open_signup())
    assert ml.request("a@example.com", ip="203.0.113.9").status is Status.SENT
    assert ml.request("b@example.com", ip="203.0.113.9").status is Status.THROTTLED


def test_custom_messages(make_ml):
    out = make_ml(messages={Status.CONTACT: "Write to us"}).request("new@example.com")
    assert out.ui_message == "Write to us"


@pytest.mark.parametrize("raw,expected", [
    ("/dash?x=1", "/dash?x=1"),
    ("https://app.example.com/dash", "/dash"),
    ("https://evil.test/dash", "/"),
    ("//evil.test", "/"),
    ("/\\evil.test", "/"),
    ("javascript:alert(1)", "/"),
    (None, "/"),
])
def test_callback_paths(raw, expected):
    assert safe_callback_path(raw, "https://app.example.com") == expected


def test_normalize_email():
    assert normalize_email(" A@B.Co ") == "a@b.co"


# ── deliver (worker) ───────────────────────────────────────────────────────────────────────────

def _deliver(ml, parts, **extra):
    ml.request("known@example.com", "/dashboard", **extra)
    [(_, payload)] = parts["spy"].calls
    assert ml.deliver(payload) is True
    return payload


def test_deliver_stores_the_nextauth_hash_of_the_mailed_token(make_ml, parts):
    ml = make_ml()
    _deliver(ml, parts)
    [msg] = parts["mailer"].sent
    assert msg.to == "known@example.com" and msg.sender == "noreply@example.com"

    link = next(w for w in msg.text.split() if w.startswith("https://app.example.com/api/auth/callback/email?"))
    q = parse_qs(urlsplit(link).query)
    assert list(parse_qs(urlsplit(link).query)) == ["callbackUrl", "token", "email"]   # NextAuth's order
    assert q["email"] == ["known@example.com"]
    assert q["callbackUrl"] == ["https://app.example.com/dashboard"]
    # What NextAuth's callback looks up == what we stored.
    stored_hash, expires = parts["store"].rows["known@example.com"]
    assert stored_hash == nextauth_hash(q["token"][0], SECRET)
    assert expires == NOW.replace(minute=30)
    assert "30 minutes" in msg.text and "&amp;token=" in msg.html     # html-escaped link


def test_a_queue_retry_of_the_same_request_sends_once(make_ml, parts):
    ml = make_ml()
    payload = _deliver(ml, parts)
    assert ml.deliver(payload) is False and len(parts["mailer"].sent) == 1


def test_a_failed_send_can_be_retried(make_ml, parts):
    class Flaky:
        def __init__(self):
            self.n = 0
            self.sent = []

        def send(self, m):
            self.n += 1
            if self.n == 1:
                raise ConnectionError("smtp down")
            self.sent.append(m)

    flaky = Flaky()
    ml = make_ml(mailer=flaky)
    ml.request("known@example.com")
    [(_, payload)] = parts["spy"].calls
    with pytest.raises(ConnectionError):
        ml.deliver(payload)
    assert ml.deliver(payload) is True and len(flaky.sent) == 1


def test_deliver_without_mailer_is_refused(make_ml, parts):
    ml = make_ml(mailer=None)
    with pytest.raises(RuntimeError, match="mailer"):
        ml.deliver({"email": "known@example.com", "request_id": "r1"})


def test_inline_dispatcher_delivers_immediately(make_ml, parts):
    ml = make_ml(dispatcher=InlineDispatcher())
    assert ml.request("known@example.com").status is Status.SENT
    assert len(parts["mailer"].sent) == 1


def test_register_with_a_registry_decorator(make_ml, parts):
    registry = {}

    def handler(name):
        def deco(fn):
            registry[name] = fn
            return fn
        return deco

    ml = make_ml()
    ml.register(handler)
    ml.request("known@example.com")
    [(task, payload)] = parts["spy"].calls
    assert registry[task](**payload) is True and len(parts["mailer"].sent) == 1


def test_bad_construction():
    from pamfilico_python_magic_link import MagicLink, MemoryTokenStore, CallableDispatcher, DefaultTemplate
    base = dict(nextauth_url="https://a.test", store=MemoryTokenStore(), dispatcher=CallableDispatcher(print),
                templates=[DefaultTemplate("A")], sender="n@a.test")
    with pytest.raises(ValueError):
        MagicLink(secret="", **base)
    with pytest.raises(ValueError):
        MagicLink(secret="s", **{**base, "nextauth_url": "a.test"})
    with pytest.raises(ValueError):
        MagicLink(secret="s", **{**base, "templates": []})
