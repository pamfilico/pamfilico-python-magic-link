import pytest

from pamfilico_python_magic_link import (GateContext, Status, allowlist, blocked_domains, first, locked, open_signup,
                                  require_account)


def ctx(email="a@example.com", exists=False):
    return GateContext(email, _exists=lambda e: exists)


def test_open_signup_allows_anyone():
    assert open_signup()(ctx()) is None


def test_require_account_allows_existing():
    assert require_account()(ctx(exists=True)) is None


def test_require_account_without_contact_is_closed():
    assert require_account()(ctx()).status is Status.CLOSED


def test_require_account_with_contact_redirects():
    out = require_account(contact_url="/contact")(ctx())
    assert out.status is Status.CONTACT and out.redirect == "/contact"


def test_locked_static_and_callable():
    assert locked()(ctx()).status is Status.LOCKED
    assert locked(False)(ctx()) is None
    switch = {"on": False}
    p = locked(lambda: switch["on"], message="maintenance")
    assert p(ctx()) is None
    switch["on"] = True
    assert p(ctx()).ui_message == "maintenance"


def test_domain_policies():
    assert allowlist(["example.com"])(ctx()) is None
    assert allowlist(["@other.com"])(ctx()).status is Status.CLOSED
    assert blocked_domains(["example.com"])(ctx()).status is Status.INVALID


def test_first_refusal_wins_and_directory_is_asked_once():
    calls = []
    c = GateContext("a@example.com", _exists=lambda e: calls.append(e) or False)
    out = first(blocked_domains(["spam.test"]), require_account(), locked())(c)
    assert out.status is Status.CLOSED
    assert c.account_exists is False and calls == ["a@example.com"]


def test_require_account_needs_a_directory():
    with pytest.raises(RuntimeError, match="directory"):
        require_account()(GateContext("a@example.com"))
