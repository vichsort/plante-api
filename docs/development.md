# Development

Setup is in the [README](../README.md#quick-start). This page covers the rest of the day-to-day.

`docker compose up -d` starts only PostgreSQL and Redis; the API and the workers run on your
machine with `uv run`.

## Workers

```bash
uv run celery -A src.workers worker --loglevel=info   # tasks (verification emails)
uv run celery -A src.workers beat --loglevel=info     # scheduled tasks (streaks); one instance only
```

With `EMAIL_BACKEND=log` (the default), verification codes are written to the worker's log.

## Checks

CI runs these four on every push and pull request:

```bash
uv run pytest                          # includes tests/architecture; Postgres and Redis via Docker
uv run ruff check src tests migrations conftest.py
uv run mypy
uv run lint-imports
```

Without Docker, the tests that need Postgres or Redis are skipped locally (they fail in CI).

Contract tests call the real providers and spend credits (~2 Kindwise credits), so they are left
out of the default run and of CI:

```bash
uv run --env-file .env pytest -m contract
```

## Migrations

```bash
uv run alembic revision --autogenerate -m "short_description"   # after changing a model
uv run alembic upgrade head
uv run alembic downgrade -1
```

## Infrastructure

```bash
docker compose down       # stop
docker compose down -v    # stop and delete the volumes (database and Redis data)
```

## Maintainer commands

The extended quota is granted from the server, with database access (no HTTP route):

```bash
uv run python -m src.bootstrap.quota_admin grant someone@school.org --days 90
uv run python -m src.bootstrap.quota_admin revoke someone@school.org
```
