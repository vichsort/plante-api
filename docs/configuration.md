# Configuration

The API reads its settings from the environment (or `.env`). [`.env.example`](../.env.example)
has every variable with a comment, and `src/bootstrap/settings.py` has the defaults.

| Variable | Default | What it does |
| :--- | :--- | :--- |
| **Database and Redis** | | |
| `DB_HOST` / `DB_PORT` / `DB_USER` / `DB_PASSWORD` / `DB_NAME` | `localhost` / `5432` / … | PostgreSQL |
| `REDIS_ENDPOINT` / `REDIS_PORT` / `REDIS_USER` / `REDIS_PASSWORD` | `localhost` / `6379` / `default` / empty | Redis (empty password for local development) |
| `REDIS_SOCKET_TIMEOUT_SECONDS` / `REDIS_CONNECT_TIMEOUT_SECONDS` | `0.5` | Raise them if Redis is remote |
| **Providers** | | |
| `KINDWISE_API_KEY` | — | Kindwise (identification and health). `PLANT_ID_API_KEY` still works as the old name |
| `PLANTNET_API_KEY` | — | PlantNet (consensus) |
| `GEMINI_API_KEY` | — | Gemini (the diagnosis add-on) |
| `CONSENSUS_ENABLED` | `true` | `false` uses Kindwise alone |
| `AI_BREAKER_FAILURE_THRESHOLD` / `AI_BREAKER_RECOVERY_TIMEOUT_SECONDS` | `5` / `30` | Each provider's circuit breaker |
| **Auth** | | |
| `SECRET_KEY` | — | Signs the JWTs and, through a derived key, the image links. The API refuses to start with the example value or under 32 characters: `openssl rand -hex 32` |
| `JWT_ALGORITHM` | `HS256` | |
| **Images** | | |
| `STORAGE_BACKEND` | `local` | `local` (a folder of the server, served by the API) or `s3` (any S3-compatible storage) |
| `STORAGE_LOCAL_ROOT` | `data/images` | The folder, with `local`. Back it up: the training dataset lives there too |
| `PUBLIC_API_URL` | `http://localhost:8000` | The API's address as the client sees it; local image links point to it |
| `IMAGE_LINK_TTL_SECONDS` | `3600` | How long an image link lasts |
| `S3_BUCKET` / `S3_ENDPOINT_URL` / `AWS_REGION` | — / — / `us-east-1` | The bucket, the endpoint (R2 or another S3-compatible storage) and the region (`auto` on R2) |
| `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` | — | Credentials for S3 and SES |
| **Email** | | |
| `EMAIL_BACKEND` | `log` | `log` (only writes to the log, codes included), `smtp` or `ses` |
| `EMAIL_FROM` | `noreply@plante.app` | Sender |
| `EMAIL_VERIFICATION_REQUIRED` | `true` | `false` while there is no provider: accounts are born verified |
| `SMTP_HOST` / `SMTP_PORT` / `SMTP_USERNAME` / `SMTP_PASSWORD` | `localhost` / `587` / empty / empty | SMTP provider |
| `SMTP_SECURITY` | `starttls` | `starttls` (587), `ssl` (465) or `none` (a local relay only) |
| **Sign-up** | | |
| `TURNSTILE_SECRET_KEY` | empty | Cloudflare Turnstile secret for the sign-up captcha; empty turns it off |
| `TERMS_VERSION` / `TERMS_URL` | `1` / — | The terms in force and the link to their text; a new version asks everyone to accept again |
| **Limits** | | |
| `QUOTA_STANDARD_MAX_PLANTS` / `QUOTA_STANDARD_DAILY_TOKENS` | `3` / `3` | Everyone's quota |
| `QUOTA_EXTENDED_MAX_PLANTS` / `QUOTA_EXTENDED_DAILY_TOKENS` | `10` / `10` | The quota the maintainer grants |
| `PROVIDER_DAILY_LIMIT` | `30` | Identifications plus diagnoses per local day, for the whole service (1 Kindwise credit each) |
| **Backup** | | Read by `docker-compose.prod.yaml`, not by the app ([how to set it up](deployment.md#backup)) |
| `COMPOSE_PROFILES` | — | `backup` turns the daily backup on |
| `BACKUP_AT` | `03:30` | Local time (`LOCAL_TIMEZONE`) |
| `BACKUP_AGE_RECIPIENT` | — | The age **public** key |
| `BACKUP_R2_ENDPOINT` / `BACKUP_R2_BUCKET` / `BACKUP_R2_KEY_ID` / `BACKUP_R2_SECRET` | — | A bucket only for the backup, with its own token |
| `BACKUP_PING_URL` | — | Called after each run (`/fail` at the end when it failed), as healthchecks.io expects |
| **App** | | |
| `LOCAL_TIMEZONE` | `America/Sao_Paulo` | The local day: watering, streaks, daily quota and the cron |
| `CORS_ORIGINS` | empty | Sites whose pages may call the API from the browser: exact origins, separated by commas (`https://planteai.org,https://www.planteai.org`). Empty when the site and the API share a domain |
| `LOG_FORMAT` | `console` | `json` (one object per line) in production |
| `LOG_LEVEL` | `INFO` | For the app, uvicorn and Celery (it replaces Celery's `--loglevel`); other libraries only log warnings and above |
| `DEBUG` | `false` | |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1` | Read by uvicorn, not by the app: the proxy addresses allowed to send `X-Forwarded-For`. Without it, the rate limit sees every client as the proxy |
