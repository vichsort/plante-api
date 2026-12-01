# identification

## Purpose

"What plant is this?" from a photo: asks the vision providers (Kindwise and PlantNet), settles the
species by consensus and saves two things with no link back between them:
- the **identification** (the user's history, personal data deleted with the user), which
  receives the feedback and is where a garden plant comes from;
- the anonymous **training sample**, through training's `ITrainingRecorder`.

Out of scope:
- the species and the reference images (catalog, through `ISpeciesRegistry`);
- the token quota and the service's daily limit (quota, through `ITokenWallet` and
  `IProviderBudget`);
- the garden plant (garden): `POST /identify` **does not create a plant**. Adding to the garden is
  a separate action that reads the identification through `IIdentificationLookup`.

## Public API

`src.modules.identification` exports domain only:

- **`IIdentificationLookup`**: `get_for_user(identification_id, user_id)` returns the
  `Identification` or raises `IdentificationNotFoundError` (it does not exist or belongs to
  another user: the API does not tell them apart). Reads inside the caller's transaction, if any.
  Garden uses it to create the plant.
- **Types:** `Identification`, `IdentificationId`, the `PlantIdentifiedEvent` event and the errors
  `IdentificationNotFoundError` and `NotAPlantError` (the latter also for Kindwise's health
  adapter).

The composition builds the module through:
- `container` (`IdentificationContainer`), which receives from the root the `KindwiseClient` and
  the Kindwise and PlantNet breakers;
- `api` (the routes `POST /identify` and `POST /identify/{id}/feedback`).

The lookup's test double lives in `tests/fakes.py` (`FakeIdentificationLookup`), with the
in-memory ports of the tests here.

## Decisions

- **Identifying:**
  - Checks only the day's tokens; the garden limit applies when adding to the garden.
  - Answers `image_url`, a signed link to the photo that expires, never the stored key.
  - The photo is cleaned before any use (`IImageSanitizer`, from shared): orientation applied,
    metadata removed (EXIF, GPS, device, date), saved again as JPEG. Accepts JPEG, PNG, WebP and
    HEIC (iPhone); another format, a file that is not an image or an image over 60 MP →
    `PLANTE_4001`.
  - No transaction stays open during the AI and storage calls. The token is reserved in a short
    transaction before the paid call (quota README); the write (species, training sample,
    identification) is one transaction, opened by the UoW here, that the other modules' services
    join.
  - Confidence below 60% (`ConfidenceScore.is_rejected`) → `PLANTE_4400`, nothing saved. From 60%
    to 84%, the answer asks for review (`needs_human_review`).
  - The provider's answer is paid, so a refusal still costs the token: low confidence,
    `NotAPlantError` and an image the provider rejects keep it, and are recorded nowhere else. A
    file the sanitizer refuses never reaches a provider: no token, no service call. A provider
    failure, the service's daily limit or a storage failure is not the user's fault: the token
    goes back.
  - Reference images that fail to download (404, timeout) are left out; the rest are fetched in
    parallel. They are extras of an answer already paid for.
  - `PlantIdentifiedEvent` goes out after the commit. Nobody consumes it yet (achievements will),
    and its `is_first_plant` is always `False` for now.
- **Feedback** (`POST /identify/{id}/feedback`): `correct | wrong | unsure` plus an optional
  species suggestion. At any time, as often as the user wants; each answer is an event on the
  training sample, without saying who gave it.
- **Consensus** (`ConsensusIdentifier`, with `CONSENSUS_ENABLED=true`; off, Kindwise alone).
  Kindwise and PlantNet in parallel (10 s timeout each), and `ConsensusPolicy` decides:
  - exact agreement → weighted average (Kindwise 60%, PlantNet 40%), `source="consensus"`;
  - genus agreement → the highest score wins, `source="consensus_partial"`, always
    `low_confidence`;
  - full disagreement → Kindwise wins unless PlantNet is 20 percentage points higher; always
    `low_confidence`;
  - one provider fails → the other decides alone (`source` = its name). Both fail →
    `NotAPlantError` wins over `InvalidImageError`, which wins over `ExternalServiceError`.
  - **Veto:** if Kindwise says the image is not a plant (`is_plant.binary == false` →
    `NotAPlantError`), the request fails with `PLANTE_4401` even if PlantNet returned a species.
    Kindwise's other failures (empty suggestions, unreadable image) do not veto.
  - Reference images come from the provider whose data won (Kindwise on exact agreement), with
    the right origin (`kindwise_similar` / `plantnet_similar`).
  - The training signals join what each provider that answered said (a failed one is left out).
- **When a provider produces `PLANTE_4001` or `PLANTE_4401`:**
  - Kindwise: an explicit `is_plant.binary == false` → `NotAPlantError` (a missing field follows
    the normal flow); an empty suggestion list → `InvalidImageError`; HTTP 400 →
    `InvalidImageError` **only** if the body contains `Invalid image` (other 400s are our malformed
    payload → `ExternalServiceError(retryable=False)` + log `provider.request_rejected`).
  - PlantNet: HTTP 400 with `Unsupported file type` or 404 with `Species not found` →
    `InvalidImageError`; other 400/404 → `ExternalServiceError(retryable=False)`. It only accepts
    multipart (JSON → 415).
- **Kindwise split by port.** `KindwiseClient` (shared) holds the URL, key and error translation;
  `KindwiseIdentifier` here only talks to `/identification`, and health has its own adapter for
  `/health_assessment`. Each endpoint's response contract (Pydantic) lives with its adapter.
- **One circuit breaker per provider**, built at the root and handed in here: Kindwise down opens
  identification and health together.
- **The identifier is chosen by a typed `Callable`** (`_pick_identifier`), not a `Selector`:
  dependency-injector's `Selector` is typed as `Any` and compared the bool as text.
- **Tests:**
  - The providers' real answers stay in `tests/fixtures/providers` (one catalog, with the health
    ones, documented in a single README); the tests here read from there.
  - Contract tests against the real APIs (`tests/contract`, outside the default run):
    `uv run --env-file .env pytest -m contract`. The keys (`KINDWISE_API_KEY`,
    `PLANTNET_API_KEY`) come from the environment, because the module does not read the
    composition's `Settings`.

### Adding an identification provider

1. An adapter in `adapters/<provider>/identifier.py` implementing `IPlantIdentifier`, with the
   answer's contract in Pydantic and only the fields used (the rest may echo user data).
2. The provider's signals (`IdentificationSignals`, from training), with nothing that identifies
   the user.
3. The provider's breaker at the root (`src/bootstrap/containers/adapters.py`) and the adapter in
   `IdentificationContainer`.
4. Tests in `tests/unit/`, with the real answer in `tests/fixtures/providers`.

## Errors

| Code | Error | HTTP | When |
| :--- | :--- | :---: | :--- |
| `PLANTE_4400_LOW_CONFIDENCE` | `LowConfidenceError` | 422 | Identification confidence below 60%. |
| `PLANTE_4401_NOT_A_PLANT` | `NotAPlantError` | 422 | Kindwise said the photo is not a plant (the image itself is readable). Also on diagnosis. |
| `PLANTE_4430_IDENTIFICATION_NOT_FOUND` | `IdentificationNotFoundError` | 404 | The identification does not exist or belongs to another user (feedback, adding to the garden). |

The routes here also return errors defined elsewhere: `PLANTE_4250_DAILY_QUOTA_EXCEEDED` and
`PLANTE_4251_SERVICE_DAILY_LIMIT_REACHED` (quota), `PLANTE_4121_TERMS_NOT_ACCEPTED` (identity: the
terms in force not accepted), `PLANTE_4001_INVALID_IMAGE`, `PLANTE_4003_IMAGE_TOO_LARGE`,
`PLANTE_4031_USER_NOT_FOUND` and `PLANTE_5010_EXTERNAL_SERVICE_ERROR` (shared).
