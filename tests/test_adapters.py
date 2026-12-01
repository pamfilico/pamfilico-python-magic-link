"""Flask and FastAPI answer identically: same route, envelope, status codes, headers."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from flask import Flask

from pamfilico_python_magic_link import MemoryRateLimiter
from pamfilico_python_magic_link.fastapi import include_magic_link
from pamfilico_python_magic_link.flask import init_magic_link

ROUTE = "/api/v1/auth/magic-link"

CASES = [
    ({"email": "known@example.com", "callbackUrl": "/x"}, 200, "sent", False, None),
    ({"email": "new@example.com"}, 200, "contact", False, "https://app.example.com/contact"),
    ({"email": "nope"}, 400, "invalid", True, None),
    ({}, 400, "invalid", True, None),
]


def flask_client(ml):
    app = Flask(__name__)
    init_magic_link(app, ml)
    c = app.test_client()
    return lambda body, headers=None: (lambda r: (r.status_code, r.get_json(), r.headers))(
        c.post(ROUTE, json=body, headers=headers or {}))


def fastapi_client(ml):
    app = FastAPI()
    include_magic_link(app, ml)
    c = TestClient(app)
    return lambda body, headers=None: (lambda r: (r.status_code, r.json(), r.headers))(
        c.post(ROUTE, json=body, headers=headers or {}))


CLIENTS = [pytest.param(flask_client, id="flask"), pytest.param(fastapi_client, id="fastapi")]


@pytest.mark.parametrize("client", CLIENTS)
@pytest.mark.parametrize("body,code,status,error,redirect", CASES)
def test_envelope(client, make_ml, body, code, status, error, redirect):
    got_code, data, _ = client(make_ml())(body)
    assert got_code == code
    assert data["error"] is error and data["data"]["status"] == status and data["data"]["redirect"] == redirect
    assert isinstance(data["ui_message"], str) and data["ui_message"]


@pytest.mark.parametrize("client", CLIENTS)
def test_throttle_sets_retry_after_and_uses_forwarded_ip(client, make_ml, parts):
    from pamfilico_python_magic_link import open_signup
    post = client(make_ml(ratelimit=MemoryRateLimiter(), rate_per_ip="1/h", policy=open_signup()))
    hdr = {"X-Forwarded-For": "203.0.113.7, 10.0.0.1"}
    assert post({"email": "a@example.com"}, hdr)[0] == 200
    code, data, headers = post({"email": "b@example.com"}, hdr)
    assert code == 429 and data["data"]["status"] == "throttled" and int(headers["Retry-After"]) > 0
    assert post({"email": "c@example.com"}, {"X-Forwarded-For": "198.51.100.2"})[0] == 200


@pytest.mark.parametrize("client", CLIENTS)
def test_sent_request_is_queued_with_its_callback(client, make_ml, parts):
    client(make_ml())({"email": "known@example.com", "callbackUrl": "https://evil.test/"})
    [(_, payload)] = parts["spy"].calls
    assert payload["callback_path"] == "/"
