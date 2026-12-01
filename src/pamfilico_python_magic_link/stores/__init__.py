"""Where issued tokens go (``TokenStore``) and who already has an account (``UserDirectory``)."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol


class TokenStore(Protocol):
    def replace(self, identifier: str, token_hash: str, expires: datetime) -> None:
        """Delete every earlier token for ``identifier``, then store this one (what the adapters do)."""


class UserDirectory(Protocol):
    def exists(self, email: str) -> bool: ...


class MemoryTokenStore:
    def __init__(self):
        self.rows: dict[str, tuple[str, datetime]] = {}

    def replace(self, identifier: str, token_hash: str, expires: datetime) -> None:
        self.rows[identifier] = (token_hash, expires)


class MemoryDirectory:
    def __init__(self, emails=()):
        self.emails = {e.lower() for e in emails}

    def exists(self, email: str) -> bool:
        return email.lower() in self.emails


class SqlAlchemyNextAuthStore:
    """The NextAuth adapter's ``user_verification_token`` (identifier, token, expires) table.

    ``session_factory`` returns a SQLAlchemy session (e.g. a ``scoped_session``/``sessionmaker``);
    ``model`` is the app's mapped class.
    """

    def __init__(self, session_factory, model, *, identifier_attr="identifier", token_attr="token",
                 expires_attr="expires"):
        self._session_factory = session_factory
        self._model = model
        self._attrs = (identifier_attr, token_attr, expires_attr)

    def replace(self, identifier: str, token_hash: str, expires: datetime) -> None:
        ident, tok, exp = self._attrs
        session = self._session_factory()
        try:
            session.query(self._model).filter(getattr(self._model, ident) == identifier).delete(
                synchronize_session=False)
            session.add(self._model(**{ident: identifier, tok: token_hash, exp: expires}))
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()


class SqlAlchemyDirectory:
    """An account exists if the user table has the email (case-insensitive)."""

    def __init__(self, session_factory, user_model, *, email_attr="email"):
        self._session_factory = session_factory
        self._model = user_model
        self._email_attr = email_attr

    def exists(self, email: str) -> bool:
        from sqlalchemy import func

        session = self._session_factory()
        try:
            column = getattr(self._model, self._email_attr)
            return session.query(self._model).filter(func.lower(column) == email.lower()).first() is not None
        finally:
            session.close()


__all__ = ["TokenStore", "UserDirectory", "MemoryTokenStore", "MemoryDirectory",
           "SqlAlchemyNextAuthStore", "SqlAlchemyDirectory"]
