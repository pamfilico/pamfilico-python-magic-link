# Changelog

## 0.1.2 — 2026-12-01

### Fixed
- `registry_envelope` writes `retry: []` (a list), the shape in-repo registries use: their worker appends
  each failure and counts them with `len()`. `retry: 0` crashed such a worker on the first send.

## 0.1.1 — 2026-12-01

- Package renamed to `pamfilico-python-magic-link` (import `pamfilico_python_magic_link`).
- Released from its source repository by CI as a clean snapshot per version.

## 0.1.0 — 2026-12-01

First release.

- `MagicLink`: `request()` (API: validate, rate-limit, gate, enqueue) and `deliver()` (worker: NextAuth-format
  token into the adapter's table, template, send). No token, link or credential in the queue payload.
- Flask (2.2 and 3.x) `init_magic_link(app, ml)` and FastAPI `include_magic_link(app, ml)`: one route, one
  envelope, statuses `sent / locked / closed / contact / throttled / invalid`.
- Policies: `open_signup`, `require_account(contact_url)`, `locked`, `allowlist`, `blocked_domains`, `first`;
  `uniform=True` to hide refusals.
- Templates: `FrontendTemplate` (React Email route with placeholders, cached, validated) → `DefaultTemplate`.
- Dispatchers: Redis list (registry or typed envelope), pamfilico-python-pubsub, any callable, inline.
- Stores: SQLAlchemy NextAuth `user_verification_token` + user directory; memory versions for tests.
- SMTP mailer with verified STARTTLS by default; idempotent delivery per request id.
- Token hashing pinned to next-auth 4.24.15 by golden vectors.
