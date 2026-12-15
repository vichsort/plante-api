# Architecture rules (PlantE API)

> This document says **what all code must follow**. What belongs to one module (purpose,
> decisions, errors) lives in that module's `README.md`; the common kernel is described in
> `src/shared/README.md`.
>
> Almost every rule here breaks CI when violated: import-linter, mypy, ruff and
> `tests/architecture/`. The ones that rely on review are marked *(review)*.

---

## 1. Principles

1. **Modular monolith, hexagonal inside.** One subdomain per module (`src/modules/<name>`).
   Inside a module the domain is pure and dependencies point inward: entries (routes, tasks) →
   use cases → entities/ports ← adapters. Things that are very alike stay together: a module is
   not a use case.
2. **Pure domain.** Only the standard library, `typing_extensions` and `structlog`. No FastAPI,
   SQLAlchemy, Pydantic, Celery, redis, httpx, PyJWT… (import-linter, indirect imports included).
3. **Dependency injection** (`dependency-injector`). A use case never builds a repository or a
   service: it receives ports. Each module has its own `container.py`; the composition
   (`src/bootstrap`) joins the containers. Adapters do not read `Settings`: the container hands them
   plain values.
4. **The use case owns the transaction (Unit of Work).** A use case receives a `uow` and works
   inside `async with self.uow as uow:`. Nothing is saved without `await uow.commit()`, and
   whatever was not committed is rolled back when the block exits (on exceptions too).
   - Events, email, codes and Redis happen **after** the commit.
   - Slow calls (AI, storage) stay **outside** the transaction: short read → external services →
     short write, reading again what it needs (e.g. the token balance).
   - There is one Postgres, so one physical transaction: each module's UoW is a view of the same
     session, and the boundary between modules is enforced by import-linter, not by separate
     sessions.
   - A call into another module that needs strong consistency (charging tokens, writing the
     training sample) goes through one of its `services`, **in the caller's transaction**. Async
     events are only for what may arrive later.
5. **Balance.** Not everything becomes a port or an abstraction. Each choice weighs real use,
   comfort, laziness and good practice. A deliberate exception is documented in the module's
   README, or in `pyproject.toml` when it is a linter exception *(review)*.
6. **Extension by adapter.** A new integration (AI provider, email…) is a new adapter for an
   existing port, with no change to the business rules.

---

## 2. Layout

### 2.1. Overall

```
src/
  main.py          # builds the app
  bootstrap/       # composition: settings, root container, Celery, FastAPI app, probes
  shared/          # common kernel and infrastructure (src/shared/README.md)
  modules/<name>/  # one subdomain per folder
  workers/         # Celery entry point (`celery -A src.workers`): only exposes `celery_app`
tests/
  testbed/         # infrastructure fixtures (Postgres, Redis, environment), a pytest plugin
  e2e/             # end-to-end characterization, across modules
  architecture/    # the rules of this document as tests
  integration/ unit/ test_*.py  # of the composition: schema and migrations, container, app, worker
migrations/        # Alembic, a single one (one Postgres)
docs/              # development, configuration, deployment and product decisions
```

Modules and the kernel **never** import the composition (`main`, `bootstrap`, `workers`): the
composition is what assembles them (import-linter).

### 2.2. Module template

```
src/modules/<name>/
  __init__.py        # barrel: the module's public API (domain only: types, services, ports, events)
  README.md          # fixed sections, see 2.3
  container.py       # the module's DI
  domain/
    entities/  value_objects/  policies/  ports/
    services/        # called by other modules, inside the caller's transaction (no commit)
    use_cases/       # entries with their own transaction (commit)
    events.py  exceptions.py
  adapters/
    persistence/{models,mappers,repositories}/
    <technology>/    # kindwise/, gemini/, redis/…
  api/   router.py  schemas.py  [deps.py]
  workers/ tasks.py
  tests/ unit/  integration/  [contract/]  fakes.py  [conftest.py]
```

- Fixed names. A folder exists only if it has content (no folder holding only `__init__.py`).
  Checked by `tests/architecture` (`test_module_layout`).
- `shared` follows the same skeleton, with one difference: its HTTP edge is the whole app's.
- A port's fakes live in the module that owns the port, in `tests/fakes.py`, and the tests of the
  modules that use the port import them from there (imports rule 3).
- Every package in `src` needs an `__init__.py` (import-linter does not see namespace packages;
  `tests/test_packages.py` checks).

### 2.3. Module README

Required sections (`tests/architecture` checks):

```markdown
# <name>

## Purpose
What the module solves and what is out of scope.

## Public API
What the barrel exposes and for whom (services, ports, types, events).

## Decisions
Choices specific to the module and why, deliberate exceptions included (the balance).

## Errors
Every error code the module defines, when it happens and its HTTP status.
```

---

## 3. Imports

Checked by import-linter (`[tool.importlinter]` in `pyproject.toml`, `uv run lint-imports`) and
by `tests/architecture` (`test_imports_go_through_barrels`).

1. **Between modules, only the root:** `from src.modules.garden import GardenPlant`, never
   `src.modules.garden.domain…`. The root exports only the public domain, so the importer's
   domain stays pure.
2. **The composition** (`src/main.py`, `src/bootstrap`) may also import each module's
   `container`, `api` and `workers`, to assemble the app. Never `adapters` or `domain` directly.
   A module's **tests** may also import the doubles another module publishes
   (`src.modules.<x>.tests.fakes`), and nothing else from inside it.
3. **The shared kernel is imported by layer:** `src.shared.domain`, `src.shared.adapters`,
   `src.shared.api`, `src.shared.workers`. A module's domain only uses `src.shared.domain`. Tests
   may also import the doubles of the kernel's ports (`src.shared.tests.fakes`).
4. **Nobody imports the barrel of a package that contains them** (e.g. a file in
   `src/modules/garden/domain/` importing `src.modules.garden`). In Python that is a circular
   import and loads everything too early. Inside a module, import the file or a sibling folder's
   barrel.
5. **Barrels export explicitly** (`__all__` or a re-export with `as`): strict mypy
   (`no_implicit_reexport`) refuses anything else.
6. **Layers:**
   - **Global:** `main` → `workers` → `bootstrap` → `modules` → `shared`. A layer only imports the
     ones below it.
   - **Inside each module:** `tests` → `api` | `workers` → `container` → `adapters` → `domain`.
   - **Inside shared:** `tests` → `api` | `workers` → `adapters` → `domain`.
   - Entries (`api`, `workers`) get adapters from the container, never by importing them.
     import-linter only enforces this for `src.workers`; inside modules and shared the layers
     allow `api`/`workers` to import `adapters`, so here the rule relies on review. Deliberate
     exceptions:
     - `src/shared/api/images.py`: the signed-link route exists only for local storage. It gets
       the instance from the container but needs the concrete type (`LocalImageStorage`) and its
       constants (`IMAGES_PATH`, `CONTENT_TYPE`).
     - `TaskCall` (`src.shared.adapters`), returned by a module's `route_event`: it is a value (a
       task name and its arguments), not an adapter doing I/O.
7. **Dependencies between modules** (no cycles; import-linter's "Dependências entre módulos"
   contract):

   ```
   health · achievements
   garden
   identification
   identity · quota · catalog · training      (base: import no module)
   ```

---

## 4. Errors

- Every error inherits from `PlantEError` (`src.shared.domain`), which is abstract: each subclass
  sets `code` and `status_code`, and the shared HTTP handler turns it into the `ApiResponse`
  envelope. What the framework raises by itself (invalid body, unknown route, wrong method,
  unexpected failure) also goes out as one of these classes, built by the handler.
- **Code `PLANTE_ABCD_NAME`:**
  - **A**, family: `4` client error, `5` server error (ours, our infrastructure or a provider's).
  - **B**, the module the class lives in: `0` shared, `1` identity, `2` quota, `3` catalog,
    `4` identification, `5` garden, `6` health, `7` achievements, `8` training.
  - **C**, kind, which fixes the HTTP status:

    | A | C | Kind | HTTP |
    | :---: | :---: | :--- | :---: |
    | 4 | 0 | invalid request | 400, 405, 413, 422 |
    | 4 | 1 | authentication | 401 |
    | 4 | 2 | permission or quota | 403 |
    | 4 | 3 | not found | 404 |
    | 4 | 4 | conflict or state | 409 |
    | 4 | 5 | limit | 429 |
    | 5 | 0 | internal | 500 |
    | 5 | 1 | external provider | 502 |
    | 5 | 3 | unavailable (our infrastructure) | 503 |

  - **D**, sequence (0–9) within each (B, C) pair, in order of creation, with no meaning of its own.
- **The client decides by `code`, never by `message`.** The message is English, for people; what a
  client needs to act on (a limit, a date) goes in `details`. A 401 only ever means "renew the
  token or sign in again".
- **A code is unique in the whole project.** From `v0.2.0` on, a published code never changes
  meaning and is never reused.
- **The catalog lives next to the code:** the `## Errors` section of the shared README (common and
  handler errors) and of each module's README (its own).
- **`tests/architecture` checks** that every code follows the format and agrees with its
  `status_code` and module, is unique, is documented in its README, and is raised or declared
  somewhere (a dead error fails the build).
- **Errors declared per use case:** each use case lists in `raises` the errors it can raise:
  - the `raise` statements in its own file are checked by a test;
  - the ones that come from policies, entities and ports are listed by hand *(review)*.

  Routes document them in OpenAPI with `error_responses(*UseCase.raises)`.

---

## 5. Workers (Celery)

- A task that calls async code uses `@run_async` (`src.shared.workers`).
- **Module tasks** (`workers/tasks.py`) are `@shared_task`, and their dependencies come by wiring
  (`Provide[<Module>Container.x]` with `@inject`), because a module cannot import the root
  container.
  - The composition wires the containers to the tasks in `src/bootstrap/wiring.py` (the same
    `wire` as the app).
  - The worker loads `src/bootstrap/worker.py`, which resets the singletons after each task: each
    task runs in a new event loop, and the Redis client is bound to the loop it was born in.
  - Tests pass the dependencies directly in the call.
- **Event → task:** each module hands over an `EventRoute` (in `workers`), and the composition
  passes them to the `CeleryPublisher` (`src.shared.adapters`). The publisher sends by task name,
  without importing the worker.
- Task arguments come in through a Pydantic model (they come from the queue, outside the process).
- Running: `celery -A src.workers worker` and, for scheduled tasks, `celery -A src.workers beat`
  (**one instance only**). Every module with tasks goes in `celery_app`'s `include`
  (`src/bootstrap/celery_config.py`); a test checks that published and scheduled tasks are
  registered.

---

## 6. Strict typing

`Any` is forbidden: neither written (`disallow_any_explicit` + ruff `ANN401`) nor coming from
expressions or decorators (`disallow_any_expr`, `disallow_any_decorated`). `cast` and
`# type: ignore` do not silence the checker.

- **Pydantic at the edges, dataclasses in the domain.**
  - Pydantic: whatever comes from outside the process (provider answers, JWT claims, Redis values,
    task arguments, request bodies).
  - Typed dataclasses: whatever is born inside it (entities, value objects, port DTOs, use case
    outputs).
  - The domain does not depend on Pydantic.
- **IDs:** one `NewType` over `UUID` per entity, generated by the domain on creation (never by the
  database). `UserId` lives in the kernel; the others in their owning module.
- **Opaque JSON:** `JsonValue` / `JsonObject` (`src.shared.domain`). Whoever needs to read a field
  uses a model of its own at the edge instead of walking the JSON.
- **Origins** are `Literal`s; text enums are `StrEnum`s.
- **Library glue:** modules that talk to libraries typed with `Any` (SQLAlchemy ORM, the
  FastAPI/dependency_injector/Celery decorators, redis-py, google-genai, PyJWT) are in a closed
  list in `pyproject.toml`, each with its reason.
  - Only the expression/decorator checks are off in them (written `Any` is still forbidden).
  - Each library is isolated in the smallest possible module (e.g. `RedisClient`, `GeminiClient`,
    `JwtTokenService`).
- Tests (`src/**/tests`, `tests/`) are outside strict mypy; ruff applies to everything.

---

## 7. Tests

- **Where:**
  - a module's tests in `src/modules/<name>/tests/` (left out of the Docker image);
  - tests across modules in `tests/e2e/`;
  - the architecture rules in `tests/architecture/`.
- **Testbed** (`tests/testbed`, loaded by the root `conftest.py`):
  - a real Postgres with the migrations' schema and a transaction rolled back per test; a real
    Redis, flushed per test;
  - fake environment variables;
  - without Docker these tests are skipped locally and fail in CI.
- **AAA is required** in module and end-to-end tests:
  - `# Arrange` (optional), `# Act` and `# Assert`, in that order;
  - `# Act & Assert` counts as both (e.g. `pytest.raises`);
  - checked by `tests/architecture`;
  - the composition's tests in `tests/` (outside `e2e/`) are still exempt.
- **Prefer real infrastructure** (testcontainers) to mocks when behavior depends on the database
  or Redis. Every fixed bug gets a test that would have failed before *(review)*.
- **Contract tests against the real providers:** outside the default run and CI, because they
  spend credits (`uv run pytest -m contract`).

---

## 8. Checklist

CI runs the four commands in [docs/development.md](docs/development.md#checks) on every push and
pull request: pytest, ruff, mypy and import-linter.
