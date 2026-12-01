# pamfilico-python-magic-link

Magic-link sign-in sent by your **backend** (Flask or FastAPI) and redeemed by **NextAuth**.

When NextAuth's Email provider sends the magic link, the Next.js process has to hold your SMTP
login. One Next.js remote-code-execution bug then exposes that login to anyone. This package moves
sending to the backend and its worker, and leaves everything else in NextAuth alone:

- **The API process** checks the address (rate limits plus your policy) and queues a send on your
  app's own queue.
- **The worker** creates the token, stores it in the NextAuth adapter's `user_verification_token`
  table **in NextAuth's own format**, and emails a link to NextAuth's own email callback.
- **NextAuth** redeems the link as it always has: `useVerificationToken`, your `signIn` callback,
  the JWT session. Your adapter and any other providers (Google, GitLab, OAuth, Credentials) are
  untouched.

```
form ── POST /api/v1/auth/magic-link ──▶ API: validate · rate-limit · gate ──▶ queue {email, path, request_id}
                                          ◀── {status: sent|locked|closed|contact|throttled|invalid}
worker ◀── queue: token → sha256(token+secret) into user_verification_token → template → SMTP
inbox ──▶ /api/auth/callback/email?token&email ──▶ NextAuth (adapter, signIn callback, session)
```

The queue payload never contains the token, the link or SMTP credentials. The API process never
needs SMTP credentials at all.

## Install

```bash
pip install "pamfilico-python-magic-link[flask,sqlalchemy,redis] @ git+https://github.com/pamfilico/pamfilico-python-magic-link.git@v0.1.0"
# Poetry: pamfilico-python-magic-link = { git = "https://github.com/pamfilico/pamfilico-python-magic-link.git", tag = "v0.1.0", extras = ["flask", "sqlalchemy", "redis"] }
```

Extras: `flask` (Flask 2.2 and 3.x), `fastapi`, `sqlalchemy`, `redis`, `pubsub`
(pamfilico-python-pubsub). The core has no dependencies.

## Use

### 1. Build one `MagicLink` from your settings

The package reads no environment variables; you pass everything in.

```python
from datetime import timedelta
from pamfilico_python_magic_link import (MagicLink, SqlAlchemyNextAuthStore, SqlAlchemyDirectory, RedisListDispatcher,
                                  RedisRateLimiter, FrontendTemplate, DefaultTemplate, SmtpMailer, SmtpConfig,
                                  require_account)

ml = MagicLink(
    secret=settings.magic_link_secret,               # == EmailProvider({ secret }) on the frontend
    nextauth_url="https://app.example.com",          # NEXTAUTH_URL
    store=SqlAlchemyNextAuthStore(DBsession, UserVerificationToken),
    directory=SqlAlchemyDirectory(DBsession, User),
    policy=require_account(contact_url="https://app.example.com/contact"),
    dispatcher=RedisListDispatcher(redis, queue="app_queue"),
    ratelimit=RedisRateLimiter(redis),               # 3 per email / 15 min, 20 per IP / hour by default
    templates=[
        FrontendTemplate("http://frontend:3000/api/email-templates/sign-in", secret=settings.internal_secret),
        DefaultTemplate("Example"),                  # used when the frontend can't serve one
    ],
    sender="noreply@example.com",
    mailer=SmtpMailer(SmtpConfig(host=..., port=2525, user=..., password=...)),   # the worker only
    max_age=timedelta(minutes=30),
)
```

### 2. Mount the route

```python
# Flask
from pamfilico_python_magic_link.flask import init_magic_link
init_magic_link(app, ml)                      # POST /api/v1/auth/magic-link

# FastAPI (a FastAPI app or an APIRouter)
from pamfilico_python_magic_link.fastapi import include_magic_link
include_magic_link(app, ml)                   # POST /api/v1/auth/magic-link
```

The request body is `{"email": "...", "callbackUrl": "/dashboard", "locale": "en"}`. Both frameworks answer
with the same envelope:

```json
{"error": false, "ui_message": "Check your inbox: we sent you a sign-in link.", "data": {"status": "sent", "redirect": null}}
```

| `data.status` | HTTP | meaning |
|---|---|---|
| `sent` | 200 | queued |
| `locked` | 200 | sign-in paused (`locked(...)` policy) |
| `closed` | 200 | no account, no new sign-ups |
| `contact` | 200 | no account; `data.redirect` points at your contact page |
| `throttled` | 429 | rate limited; `Retry-After` header and `data.retry_after` |
| `invalid` | 400 | not an email address, or a blocked domain |

Pass `uniform=True` if you'd rather nobody can tell whether an address has an account. Every
`closed` or `contact` then answers `sent`, and nothing is mailed.

### 3. Register the send with your worker

The package doesn't run a worker. Register its one task, `auth.magic_link.send`, with the registry you
already have:

```python
# pamfilico-python-pubsub, or an in-repo app/events/registry.py, or any `@handler(name)` decorator
ml.register(handler)

# or by hand
@handler(ml.task_name)
def send_magic_link(**payload):
    ml.handle(**payload)
```

Dispatchers:
- `RedisListDispatcher(redis, queue)`: RPUSHes `{task_name, kwargs, retry: [], status}`. Pass
  `envelope=typed_envelope` if your worker expects `{type, ...}` instead.
- `PubsubDispatcher()`: uses `pamfilico_python_pubsub.publish_event`.
- `CallableDispatcher(fn)`: Celery, RQ, or anything else.
- `InlineDispatcher()`: sends during the request, for development only.

Retries are safe: `deliver` sends at most once per `request_id` (pass `idempotency_redis=` to share that
across workers). If a send fails, the request is released so your queue's retry can try again.

### 4. Frontend (NextAuth v4)

Keep the Email provider, give it its own secret, and never let it send:

```ts
EmailProvider({
  secret: process.env.MAGIC_LINK_SECRET,   // same value as MagicLink(secret=...); NOT NEXTAUTH_SECRET
  maxAge: 30 * 60,                          // match max_age
  async sendVerificationRequest() { throw new Error("magic links are sent by the backend"); },
}),
```

The login form POSTs the email to the backend route and shows `ui_message`. When there is a `redirect`
(for `contact`), it follows it. The provider has no `server` config, so `EMAIL_SERVER_*` can leave the
frontend's environment entirely.

## Templates

`FrontendTemplate` GETs `{"subject", "html", "text"}` from a frontend route (`?locale=` is added when known).
The route renders your React Email component with **placeholders**, which the backend fills in:
`{{url}}`, `{{host}}`, `{{email}}`, `{{expires_minutes}}`. Values are HTML-escaped in `html`.

```ts
// app/api/email-templates/sign-in/route.ts
import { render } from "@react-email/render";
import SignInEmail from "@/emails/SignInEmail";

export async function GET(req: Request) {
  if (req.headers.get("x-internal-secret") !== process.env.INTERNAL_API_SECRET) return new Response(null, { status: 404 });
  const el = <SignInEmail url="{{url}}" email="{{email}}" expiresMinutes="{{expires_minutes}}" />;
  return Response.json({ subject: "Sign in to Example", html: await render(el), text: await render(el, { plainText: true }) });
}
```

The frontend never sees a real link, so a compromised frontend can't collect sign-in tokens, and the
template can be cached (10 min per locale by default).

`FrontendTemplate` falls back to the next source on any of these: a non-200 status, a timeout (3 s),
invalid JSON, no `{{url}}` in both html and text, or a response over 256 KB. End the list with
`DefaultTemplate(product)`, a plain built-in email, so sign-in never depends on the frontend being up.
Block the route at your edge (it is for the worker only).

## Policies

```python
from pamfilico_python_magic_link import open_signup, require_account, locked, allowlist, blocked_domains, first

policy = first(
    locked(lambda: settings.sign_in_locked, message="Sign-in is paused for maintenance."),
    blocked_domains(["mailinator.com"]),
    require_account(contact_url="/contact"),     # or require_account() → "closed"
)
```

A policy is any callable `ctx -> Outcome | None` (where `None` means allow). `ctx` has `email`, `domain`, `ip`,
`locale` and a lazy `account_exists`.

## Security notes

- The token is created in the worker, and only its hash (`sha256(token + secret)`) is stored. It is
  single-use, because NextAuth deletes it on redeem, and it expires after `max_age`.
- `callbackUrl` must be a path on your own origin; anything else becomes `/`.
- SMTP: STARTTLS with certificate verification by default; `SmtpConfig.__repr__` hides the password.
- The adapter routes NextAuth calls (`/auth/next/*`) should require an internal secret and be blocked
  at your edge. This package doesn't serve them, but they are the other half of the flow.

## Develop

```bash
uv venv -p 3.12 .venv && uv pip install -p .venv -e ".[test]"
.venv/bin/python -m pytest
```

The token format is pinned by golden vectors produced by next-auth 4.24.15's own `hashToken`
(`tests/test_tokens.py`).

## License

MIT
