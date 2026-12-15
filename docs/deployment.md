# Deployment

The first target is a home server behind Cloudflare, with very little traffic; AWS may come later.
Variables are described in [configuration.md](configuration.md).

## Running it

[`docker-compose.prod.yaml`](../docker-compose.prod.yaml) runs the whole service on one server,
except the reverse proxy:

```bash
cp .env.example .env   # then fill it in; chmod 600 .env
docker compose -f docker-compose.prod.yaml up -d --build
```

Use the same command to update: the migrations run first, and the API, the worker and the
scheduler only start if they succeed. For the passwords, use `openssl rand -hex 32`: they go into
connection URLs, where symbols such as `@` or `/` break them.

One image (`Dockerfile`) runs every process:

- `migrate`: `alembic upgrade head`, once per start;
- `api`: published only on the server's own `127.0.0.1:8000`, for the proxy;
- `worker`: `celery -A src.workers worker`;
- `beat`: the scheduler, **one instance only**.

The data lives in named volumes: `postgres`, `redis`, `images` (with local storage) and `beat` (the
schedule file, safe to lose). `docker compose down` keeps them; `down -v` deletes them.

Maintainer commands run inside the container:

```bash
docker compose -f docker-compose.prod.yaml exec api python -m src.bootstrap.quota_admin grant someone@school.org --days 90
```

## Logs

The compose file sets `LOG_FORMAT=json`. Every process writes to stderr, one object per line, with
`event`, `level`, `logger`, `timestamp` and, inside a request or a task, `correlation_id` (the same
one the client gets in `X-Correlation-ID`, and the same from a request to the tasks it starts). The
migrations are the exception: Alembic writes plain text.

Events worth an alert: `provider.misconfigured` (a key was refused), `quota.refund_failed`,
`event.publish_failed`, `account.photos_not_deleted` (files to remove by hand) and
`api.request_failed`.

Only the app, uvicorn and Celery log below `WARNING` (`src/bootstrap/log_config.py`). Keep it that
way: httpx logs every URL at `INFO`, and PlantNet takes its key in the URL.

## Reverse proxy

- Cap the request body at ~16 MB. The API refuses photos over 15 MB, but only after Starlette has
  spooled the whole body to disk; only the proxy stops it earlier.
- Keep `/health/*` internal.
- Set `FORWARDED_ALLOW_IPS` to the proxy's address (or `cloudflared`'s, with a Cloudflare Tunnel,
  which opens no ports and hides the home IP). Otherwise the rate limit sees every client as the
  proxy. With the proxy on the server itself, the container sees it as the compose network's gateway:
  `FORWARDED_ALLOW_IPS=172.16.0.0/12` covers Docker's default networks.
- If the site calls the API from another origin, set `CORS_ORIGINS` (e.g. `https://planteai.org`).

## Image storage

The database keeps keys, not URLs, so moving between backends is copying files. Rules in
`src/shared/README.md`.

- **`local`** (default): set `STORAGE_LOCAL_ROOT` and `PUBLIC_API_URL`. In Docker, the folder is a
  volume shared by the API and the workers. Back it up: the training dataset lives there.
- **Cloudflare R2**: enable R2 in the Cloudflare dashboard (it asks for a card), create the bucket
  and an API token, then `STORAGE_BACKEND=s3`, `S3_ENDPOINT_URL`, `AWS_REGION=auto`, `S3_BUCKET`
  and the keys.

## Email

Rules in `src/modules/identity/README.md`.

- **No provider yet:** `EMAIL_VERIFICATION_REQUIRED=false`. Accounts are born verified and an
  email change applies at once. Accepted risks: someone signing up with an address that is not
  theirs (fixed by hand) and throwaway accounts (held back by the captcha and the daily cap).
- **With a provider:** a free account (Resend 3,000 a month, Brevo 300 a day), its SPF/DKIM
  records in Cloudflare's DNS (Resend uses its own subdomain and leaves email forwarding alone),
  `EMAIL_BACKEND=smtp` and `SMTP_*`, then `EMAIL_VERIFICATION_REQUIRED=true`.
- There is no password reset yet: it depends on email.

## Captcha

Cloudflare dashboard → Turnstile → Add widget, hostnames = the site's domain and `localhost`,
Managed mode. The site key goes in the site (the token is sent as `captcha_token` to
`/auth/register`); the secret goes in `TURNSTILE_SECRET_KEY`.

## Terms

The text lives on the site. It must say that photos are sent to the identification providers
(Kindwise may train on them and redistribute them under CC BY-SA 4.0, T&C 17.5) and become an
anonymous dataset. Then set `TERMS_URL`, and raise `TERMS_VERSION` whenever the text changes. The
site reads `GET /terms` and sends `accepted_terms_version` on sign-up.

## Provider credits

Each `/identify` and `/diagnose` spends one Kindwise credit. Set `PROVIDER_DAILY_LIMIT` to what the
credits bought can sustain, and match the limit in the Kindwise dashboard.
