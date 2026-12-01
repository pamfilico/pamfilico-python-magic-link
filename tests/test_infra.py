"""Stores (SQLAlchemy on SQLite), dispatchers (fakeredis) and the SMTP mailer (fake connection)."""

import json
from datetime import datetime, timedelta

import fakeredis
from sqlalchemy import Column, DateTime, String, create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

from pamfilico_python_magic_link import (Message, PubsubDispatcher, RedisListDispatcher, SmtpConfig, SmtpMailer,
                                  SqlAlchemyDirectory, SqlAlchemyNextAuthStore, typed_envelope)

Base = declarative_base()


class User(Base):
    __tablename__ = "user"
    id = Column(String, primary_key=True)
    email = Column(String)


class UserVerificationToken(Base):
    __tablename__ = "user_verification_token"
    identifier = Column(String, primary_key=True)
    token = Column(String, primary_key=True)
    expires = Column(DateTime)


def _sessions():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)


def test_store_replaces_earlier_tokens_for_the_identifier():
    Session = _sessions()
    store = SqlAlchemyNextAuthStore(Session, UserVerificationToken)
    when = datetime(2026, 12, 1, 12)
    store.replace("a@x.test", "h1", when)
    store.replace("a@x.test", "h2", when + timedelta(minutes=1))
    store.replace("b@x.test", "h3", when)
    rows = {(r.identifier, r.token) for r in Session().query(UserVerificationToken)}
    assert rows == {("a@x.test", "h2"), ("b@x.test", "h3")}


def test_directory_is_case_insensitive():
    Session = _sessions()
    s = Session()
    s.add(User(id="1", email="Known@X.test"))
    s.commit()
    d = SqlAlchemyDirectory(Session, User)
    assert d.exists("known@x.test") and not d.exists("other@x.test")


def test_redis_list_dispatcher_envelopes():
    r = fakeredis.FakeStrictRedis()
    RedisListDispatcher(r, "q").dispatch("auth.magic_link.send", {"email": "a@x.test"})
    RedisListDispatcher(r, "q", envelope=typed_envelope).dispatch("auth.magic_link.send", {"email": "b@x.test"})
    first, second = (json.loads(x) for x in r.lrange("q", 0, -1))
    assert first == {"task_name": "auth.magic_link.send", "kwargs": {"email": "a@x.test"}, "retry": [],
                     "status": "pending"}
    assert second == {"type": "auth.magic_link.send", "email": "b@x.test"}


def test_pubsub_dispatcher_calls_publish_event():
    calls = []
    PubsubDispatcher(publish=lambda name, **kw: calls.append((name, kw))).dispatch("t", {"email": "a@x.test"})
    assert calls == [("t", {"email": "a@x.test"})]


class FakeSMTP:
    instances = []

    def __init__(self, host, port, timeout=None, context=None):
        self.host, self.port, self.events = host, port, []
        FakeSMTP.instances.append(self)

    def starttls(self, context=None):
        self.events.append(("starttls", context.verify_mode))

    def login(self, user, password):
        self.events.append(("login", user))

    def send_message(self, msg):
        self.events.append(("send", msg))

    def quit(self):
        self.events.append(("quit",))


def test_smtp_mailer_starttls_verified_login_and_headers():
    import ssl
    FakeSMTP.instances.clear()
    mailer = SmtpMailer(SmtpConfig("mail.example.com", 2525, "u", "p"), smtp_factory=FakeSMTP)
    mailer.send(Message("to@x.test", "noreply@x.test", "Sign in", "<a>x</a>", "x"))
    [conn] = FakeSMTP.instances
    kinds = [e[0] for e in conn.events]
    assert kinds == ["starttls", "login", "send", "quit"]
    assert conn.events[0][1] == ssl.CERT_REQUIRED
    msg = conn.events[2][1]
    assert msg["Auto-Submitted"] == "auto-generated" and msg["From"] == "noreply@x.test"
    assert msg.is_multipart()


def test_smtp_config_never_shows_the_password():
    assert "p4ss" not in repr(SmtpConfig("h", password="p4ss"))
