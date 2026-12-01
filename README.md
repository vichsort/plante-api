<div align="center">

<img src="assets/logo.svg" alt="PlantE Logo" width="120" />

# PlantE API

**Plant identification and care for home growers.**

[![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square&logo=python&logoColor=white)](https://python.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688?style=flat-square&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?style=flat-square&logo=postgresql&logoColor=white)](https://postgresql.org)
[![Redis](https://img.shields.io/badge/Redis-7-DC382D?style=flat-square&logo=redis&logoColor=white)](https://redis.io)
[![Celery](https://img.shields.io/badge/Celery-5.4-37814A?style=flat-square&logo=celery&logoColor=white)](https://docs.celeryq.dev)
[![License: MIT](https://img.shields.io/badge/License-MIT-22c55e?style=flat-square)](LICENSE)

</div>

---

PlantE turns a photo into the plant's species, a health diagnosis and a watering routine. Every
photo also feeds an anonymous dataset of Brazilian home plants, meant to train an open model of
our own. It is a non-profit, open source project born in a technical course class; see
[planteai.org](https://www.planteai.org).

This repository is the backend: a modular monolith, hexagonal inside each module.

## Features

- **Identification** by photo: Kindwise, with PlantNet as a second opinion (consensus).
- **Health diagnosis**: diseases and pests from Kindwise; Gemini adds a recovery plan when the
  plant looks sick.
- **Garden and watering**: due dates on the local calendar and a streak for on-time waterings.
- **Anonymous training dataset**: each identification and diagnosis writes a sample with no
  personal data, toward an open model of our own ([plan](docs/dataset-and-model.md)).
- **Quota by request, no paid plan**: a `standard` level for everyone and an `extended` one the
  maintainer grants ([why](docs/decisions/funding-and-quota.md)).
- **Achievements**: the catalog exists; the rule that grants them does not yet.

## Quick start

Needs Python 3.12, [uv](https://docs.astral.sh/uv/) and Docker (for PostgreSQL and Redis).

```bash
git clone https://github.com/vichsort/plante-api.git && cd plante-api
uv sync --extra dev
cp .env.example .env              # set SECRET_KEY: openssl rand -hex 32
docker compose up -d              # PostgreSQL and Redis
uv run alembic upgrade head
uv run uvicorn src.main:app --reload
```

The API runs on `http://localhost:8000`, with interactive docs at `/docs`.

## Documentation

| | |
| :--- | :--- |
| [`docs/development.md`](docs/development.md) | Running the workers, tests, checks and migrations |
| [`docs/configuration.md`](docs/configuration.md) | Every environment variable |
| [`docs/deployment.md`](docs/deployment.md) | Running it in production: storage, email, captcha, terms, proxy |
| [`docs/dataset-and-model.md`](docs/dataset-and-model.md) | The anonymous dataset and the plan for an open model |
| [`ARCHITECTURE.md`](ARCHITECTURE.md) | The rules all code follows (most are checked in CI) |
| `src/modules/<name>/README.md` | Each module's purpose, decisions and error codes |
| [`docs/decisions/`](docs/decisions/) | Product decisions and discarded ideas |

## Contributing

Fork, branch (`feat/my-feature`), follow [`ARCHITECTURE.md`](ARCHITECTURE.md), add tests and open
a pull request. For anything that touches the architecture, open an
[issue](https://github.com/vichsort/plante-api/issues) first.

## License

MIT. See [LICENSE](LICENSE).
