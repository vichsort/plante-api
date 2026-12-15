# shared

## Purpose

The kernel and infrastructure common to every module. **No business rules**: only pure types,
technical capabilities (database, Redis, image storage, images, resilience, the providers' HTTP
clients) and the whole app's HTTP edge (envelope, errors, middlewares).

Something belongs here when two or more modules need it **and** no module is its natural owner.
If a module owns it, it lives in that module and the others import its barrel.

## Public API

Imported by layer, never by the root nor from inside a layer (`tests/architecture` checks):

| Layer | What it exposes |
| :--- | :--- |
| `src.shared.domain` | `UserId`, `LocalCalendar`, `JsonValue`/`JsonObject`, `DomainEvent`, `PlantEError` and the common errors, the ports `IImageStorage`, `IImageSanitizer`, `IDomainPublisher`, `IAccessTokenVerifier` |
| `src.shared.adapters` | `CeleryPublisher`/`TaskCall`/`EventRoute` (events → tasks), `Base`/`AuditMixin`/`enum_values` (SQLAlchemy), `build_engine`/`build_session_factory`, `RedisClient`, `LocalImageStorage`/`S3ImageStorage`, `PillowImageSanitizer`, `CircuitBreaker`, `GeminiClient`, `KindwiseClient`, `translate_provider_errors` and the providers' JSON parsing |
| `src.shared.api` | `ApiResponse`/`MessageResponse`, `register_exception_handlers`, `error_responses`/`COMMON_ERROR_RESPONSES`, `CurrentUserId`/`install_authentication`, `images_router`/`install_image_links` (the local storage's links), the middlewares (correlation, audit, rate limit, security headers) and `install_cors` |
| `src.shared.workers` | `run_async` (a Celery task that calls async code) and `on_task_loop_end` (cleanup at the end of a task, inside its loop) |

A module's domain may only use `src.shared.domain` (import-linter keeps frameworks out of the
domain, indirect imports included).

## Decisions

- **Images: the mechanism here, the policy in the module.** Storing files and signing links is
  technical and lives in `adapters/storage`; which photo goes out and to whom is each module's
  rule.
  - **The database keeps keys, never URLs** (`identifications/<user>/<species>/<uuid>.jpg`). The
    client gets a signed link that expires (`IImageStorage.signed_url`, lifetime in
    `IMAGE_LINK_TTL_SECONDS`): an `<img>` cannot send the token, so whoever holds the link sees the
    image until then. Keys are the same in every backend, so moving storage is copying files.
  - **Two backends, chosen by `STORAGE_BACKEND`:** `local` (default) keeps the files in a folder
    of the server (`STORAGE_LOCAL_ROOT`) and the API serves them on `/images/<key>`, with links
    signed by HMAC under a key derived from `SECRET_KEY`; `s3` is any S3-compatible storage (AWS,
    or Cloudflare R2 with `S3_ENDPOINT_URL`), with private objects and presigned links.
    - Local links last between one and two lifetimes: the deadline moves in steps, so a photo's
      link stays the same for a while and the browser can cache it. The `/images` route has its
      own rate limit scope, 300 a minute by IP (an `<img>` sends no token, and a garden page asks
      for one image per plant), apart from the general one.
    - With `local`, the API, the workers and the backups need the same folder (a volume in
      Docker); the training dataset lives there too.
  - **A user's photos live under their prefix** (`identifications/{user_id}/…`, diagnosis photos
    included): deleting an account deletes the whole prefix (`delete_user_images`) without knowing
    which modules kept keys. Training copies live in `training/…`, with no owner. Photos saved
    before this rule have no prefix and are left out of that cleanup.
  - **It becomes a `media` module** when images get rules of their own: ownership, lifecycle,
    direct uploads from the app (signed PUT), thumbnails.
  - Already known for the real app: the app's cache needs a stable key (the image ID), because the
    link changes; cached lists expire; with a CDN, the CDN signs, not the storage.
- **Thin provider clients.** Kindwise and Gemini serve more than one module. Only the common part
  lives here (HTTP client, key, timeout, HTTP error → `ExternalServiceError`), with no botany
  types. Each module has its own adapter, with its endpoint and parsing.
  - `PROVIDER_TIMEOUT`: 30 s to read (httpx's default 5 s cut slow answers the provider had
    already charged for), 5 s to connect. In consensus mode each provider is still capped at 10 s.
- **One circuit breaker per provider**, built by the composition (`src/bootstrap`) and handed to
  every module that uses that provider: Kindwise down opens identification and health together.
- **Route authentication here, token issuing in identity.** Every authenticated route, in any
  module, uses `CurrentUserId`; a module cannot import another's HTTP edge, so the dependency
  cannot live in identity. It asks the `IAccessTokenVerifier` port for the token's owner, which
  the token issuer implements; the composition connects the two (`install_authentication`, with
  the container's provider, so a test override holds here too). That is also why
  `UnauthorizedError` belongs to the kernel.
- **Rate limit without knowing identity.** The middleware receives a decoder that returns the
  token's owner or `None` (an invalid token counts by IP): `IAccessTokenVerifier.owner_of`,
  connected in `src/main.py`. The sensitive and anonymous routes are still a list of paths in the
  middleware; if it grows, each module will provide its own through the composition.
- **CORS with exact origins and no cookies** (`CORS_ORIGINS`, off by default). The token goes in the
  `Authorization` header, so credentials stay off, and a wildcard is refused on startup. It is the
  outermost middleware, and a 500 is answered just inside it: otherwise the browser hides a 429 or
  a 500 from the site as a network failure.
- **`UserNotFoundError` lives with `UserId`.** Every module keeps user IDs, and a base module
  (e.g. quota) may find out the account is gone without being allowed to import identity.
- **`LocalCalendar` (which day it is for the user)** serves watering (garden) and the daily quota
  (quota); the time zone comes from `LOCAL_TIMEZONE`.
- **Events become tasks through the modules' routes.** The `CeleryPublisher` knows no event: each
  module with tasks hands over an `EventRoute` (event → `TaskCall`, by task name), and the
  composition joins them. An event with no route is only logged.
  - Best effort: events go out after the commit, so a broker outage is logged
    (`event.publish_failed`) and the request still succeeds (a sign-up whose code email was lost
    is recovered by `POST /auth/resend-verification`). The send runs in a thread, since the
    Celery client blocks while it retries.
- **Probes live in the composition** (`src/bootstrap/probes.py`), not here: readiness needs the
  container (engine and Redis built).

## Errors

Base: `PlantEError`, abstract (no code; instantiating it directly is a bug and becomes a 500).
Every error in the project inherits from it; the HTTP handler (`register_exception_handlers`)
turns it into the envelope. An error without details goes out with `details: null`.

| Code | Error | HTTP | When |
| :--- | :--- | :---: | :--- |
| `PLANTE_4000_VALIDATION_ERROR` | `InvalidRequestError` | 422 | Invalid body, query or path (built by the handler; only `loc`/`msg`/`type` in the details), or another 4xx from the framework itself (e.g. an unreadable body). |
| `PLANTE_4001_INVALID_IMAGE` | `InvalidImageError` | 400 | Unreadable image, a format not accepted (only JPEG/PNG/WebP/HEIC) or over 60 MP. A readable photo with no plant is identification's `PLANTE_4401_NOT_A_PLANT`. |
| `PLANTE_4002_METHOD_NOT_ALLOWED` | `MethodNotAllowedError` | 405 | The route exists, but not with that method (built by the handler; keeps the `Allow` header). |
| `PLANTE_4003_IMAGE_TOO_LARGE` | `ImageTooLargeError` | 413 | A file over 15 MB (`details.max_bytes`) on `/identify` and `/diagnose`, refused before it is read. |
| `PLANTE_4010_UNAUTHORIZED` | `UnauthorizedError` | 401 | Token missing, invalid or expired. Only that: the app renews the token or asks for a new login. |
| `PLANTE_4030_ROUTE_NOT_FOUND` | `RouteNotFoundError` | 404 | No route with that path (built by the handler). |
| `PLANTE_4031_USER_NOT_FOUND` | `UserNotFoundError` | 404 | The token's user has no account. |
| `PLANTE_4032_IMAGE_NOT_FOUND` | `ImageNotFoundError` | 404 | An image link that is invalid, expired or for a photo that no longer exists (without saying which), or the storage is not local. |
| `PLANTE_4050_RATE_LIMIT_EXCEEDED` | `RateLimitExceededError` | 429 | Per-minute limit: 60 on general routes, 300 on images (`/images/*`), 15 on sensitive ones (login, register, verify-email, resend-verification, identify, diagnose, profile/email; refresh counts as general). Anonymous requests count by IP; authenticated ones by user. Also an email change within the code's one-minute cooldown. |
| `PLANTE_5000_INTERNAL_ERROR` | `InternalError` | 500 | Unexpected failure (built by the handler; details only in the log). |
| `PLANTE_5010_EXTERNAL_SERVICE_ERROR` | `ExternalServiceError` | 502 | An external provider failed (Kindwise, PlantNet, Gemini, AWS). |
| `PLANTE_5030_SERVICE_UNAVAILABLE` | `ServiceUnavailableError` | 503 | Our infrastructure is not answering: readiness (Postgres or Redis) or Redis unreachable during a route. Counts for the circuit breaker. A command Redis refuses (e.g. `WRONGTYPE`) is our bug: 5000. |

**`ExternalServiceError.retryable`:**
- `True`: a transient failure (network, timeout, 5xx, 429). Only these count toward opening the
  circuit breaker.
- `False`: the provider rejected the request (our payload is invalid, a 401/403 from a misconfigured
  key, logged as `provider.misconfigured`). Does not open the circuit.
- An open circuit also answers `PLANTE_5010`.
- An answer outside the provider's contract is the provider's failure: `retryable=False` + the log
  `provider.unexpected_response`.

**Envelope** of every response, success or error:

```json
{
  "ok": false,
  "data": null,
  "error": { "code": "PLANTE_4050_RATE_LIMIT_EXCEEDED", "message": "...", "details": { "limit": 15 } },
  "meta": { "timestamp": "2026-10-16T16:35:00Z" }
}
```
