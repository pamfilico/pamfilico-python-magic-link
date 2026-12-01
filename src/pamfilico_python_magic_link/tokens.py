"""Tokens in NextAuth v4's own format, so NextAuth's email callback redeems what we issue.

next-auth 4.24 ``core/lib/utils.js`` ``hashToken``::

    sha256(`${token}${provider.secret ?? secret}`).digest("hex")

The adapter stores that hash; the link carries the raw token. Give the Email provider its own
``secret`` (``MAGIC_LINK_SECRET``) and the backend never needs ``NEXTAUTH_SECRET``.
"""

from __future__ import annotations

import hashlib
import secrets


def new_token() -> str:
    """32 random bytes, hex: what NextAuth itself generates."""
    return secrets.token_hex(32)


def nextauth_hash(token: str, secret: str) -> str:
    """The value NextAuth looks up in ``useVerificationToken`` for ``token``."""
    if not secret:
        raise ValueError("a magic-link secret is required")
    return hashlib.sha256(f"{token}{secret}".encode()).hexdigest()
