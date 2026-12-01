"""Magic-link sign-in from the backend, redeemed by NextAuth.

The API gates the address and queues the send. The worker issues a NextAuth-format token into the
adapter's table and mails it. NextAuth's own email callback redeems it, so the adapter, sessions and
every other provider stay as they are. Flask: ``pamfilico_python_magic_link.flask.init_magic_link``.
FastAPI: ``pamfilico_python_magic_link.fastapi.include_magic_link``.
"""

from .core import TASK_NAME, MagicLink, normalize_email, safe_callback_path
from .dispatch import (CallableDispatcher, InlineDispatcher, PubsubDispatcher, RedisListDispatcher,
                       registry_envelope, typed_envelope)
from .mailers import ConsoleMailer, MemoryMailer, Message, SmtpConfig, SmtpMailer
from .outcome import Outcome, Status
from .policy import GateContext, allowlist, blocked_domains, first, locked, open_signup, require_account
from .ratelimit import MemoryRateLimiter, RedisRateLimiter
from .stores import MemoryDirectory, MemoryTokenStore, SqlAlchemyDirectory, SqlAlchemyNextAuthStore
from .templates import DefaultTemplate, FrontendTemplate, Template
from .tokens import new_token, nextauth_hash

__version__ = "0.1.2"

__all__ = [
    "MagicLink", "TASK_NAME", "normalize_email", "safe_callback_path",
    "Outcome", "Status",
    "GateContext", "open_signup", "require_account", "locked", "allowlist", "blocked_domains", "first",
    "MemoryRateLimiter", "RedisRateLimiter",
    "MemoryTokenStore", "MemoryDirectory", "SqlAlchemyNextAuthStore", "SqlAlchemyDirectory",
    "RedisListDispatcher", "PubsubDispatcher", "CallableDispatcher", "InlineDispatcher",
    "registry_envelope", "typed_envelope",
    "Template", "DefaultTemplate", "FrontendTemplate",
    "Message", "SmtpConfig", "SmtpMailer", "MemoryMailer", "ConsoleMailer",
    "new_token", "nextauth_hash",
    "__version__",
]
