# health

## Purpose

The health diagnosis of a garden plant from a photo: it analyzes the symptoms (Kindwise), rates
the severity (`healthy`, `low`, `moderate`, `high`, `critical`), suggests a recovery plan (Gemini,
when the plant looks sick and the balance allows) and saves two things with no link back between
them:
- the **diagnosis** (`HealthRecord`, the user's history, personal data deleted with the user and
  with the plant), which receives the feedback;
- the anonymous **health training sample**, through training's `ITrainingRecorder`.

Out of scope:
- the plant (garden, through `IPlantLookup`): only a plant in the user's garden can be diagnosed;
- the token quota and the service's daily limit (quota, through `ITokenWallet` and
  `IProviderBudget`);
- the user's region for training (identity, through `IUserDirectory`);
- the dataset vocabulary (`HealthSeverity`, `HealthSource`, `HealthSignals`) and the feedback,
  which belong to training.

## Public API

`src.modules.health` exports domain only: `HealthRecord`, `HealthRecordId` and
`HealthRecordNotFoundError`. No module uses health today (top of the dependencies, next to
achievements).

The composition builds the module through:
- `container` (`HealthContainer`), which receives from the root the `KindwiseClient` and the
  Kindwise breaker (the same as identification's) and the Gemini key;
- `api` (the routes `POST /diagnose`, `POST /diagnose/{id}/feedback` and
  `GET /diagnose/history/{user_plant_id}`).

## Decisions

- **Diagnosing** (`POST /diagnose`, `user_plant_id` and the photo; optional `latitude`/`longitude`):
  - A short read before the providers: the user's region, the plant (404 if it is not theirs) and
    the balance (`ensure_can_diagnose`; without tokens nothing is sent to the providers).
  - The photo goes to Kindwise (`/health_assessment`) without metadata (`IImageSanitizer`).
  - **Gemini add-on:** only when Kindwise's health probability is below **0.5** and the balance
    covers the extra token (`can_enrich_diagnosis`). If Gemini fails, the diagnosis is Kindwise's
    alone (log `diagnose.enrichment_unavailable`). The threshold is a health rule, not a quota one.
    Both tokens are reserved before their calls (quota README): the extra one is refunded if
    Gemini fails, and if another request spent it meanwhile the diagnosis is Kindwise only.
  - Vitality comes from Gemini if it answered, otherwise it is Kindwise's health probability. The
    severity follows from vitality: ≥ 0.85 `healthy`; ≥ 0.65 `low`; ≥ 0.45 `moderate`; ≥ 0.25
    `high`; below, `critical`. The `severity` Gemini returns is ignored.
  - A short write at the end, on the locked balance: 1 token for the diagnosis and 1 more only if
    Gemini's add-on was delivered.
  - The diagnosis keeps `training_sample_id` (a one-way link to the sample). The sample has its own
    copy of the photo, Kindwise's typed signals, the month, the region, the coarse GPS grid, and
    the diseases' reference images (Kindwise's, not the user's), rehosted. Whether those reference
    images may ever be exported for training waits on Kindwise's answer (`docs/dataset-and-model.md`).
  - The answer returns Kindwise's reference URLs as they came (`similar_images_urls`).
  - Like `/identify`, a refusal still costs the diagnosis token (the answer was paid), and a
    reference image that fails to download is left out instead of failing the diagnosis.
- **Feedback** (`POST /diagnose/{id}/feedback`): `correct | wrong | unsure`, at any time, becomes
  an event on the training sample (`HealthLabel`). Checks the owner with
  `health_records.get_for_user` (another user's is a 404, like a missing one).
- **History** (`GET /diagnose/history/{user_plant_id}?limit=`): the plant's diagnoses, newest
  first (20 by default, 100 at most); another user's plant is a 404.
- **Kindwise and Gemini split by port (ISP):** Kindwise's health adapter lives here, with its copy
  of that endpoint's response contract, on top of shared's `KindwiseClient`. A photo that is not a
  plant (`is_plant.binary == false`) becomes `NotAPlantError` (identification's, the same rule as
  `/identify`); a Kindwise 400 is an invalid image only with `Invalid image data`.
- **One breaker per provider:** `CircuitBreakerHealthAnalyzer` uses the composition's Kindwise
  breaker; Kindwise down opens identification and health together. Gemini has no breaker (it is
  already an optional add-on).
- **`IHealthEnricher.analyze_disease`** is unused on purpose: it is the base of deep analysis
  (decided after `v0.2.0`).
- **Today** the diagnosis photo is saved with `upload_identification_image` (the same prefix as
  identification photos, with vitality in place of confidence), and deleting the account takes it
  along. The contract does not change.
- **The client gets `image_url`, a signed link that expires** (in the diagnosis and in the
  history), never the stored key (images rule in `src/shared/README.md`). The diseases' reference
  images (`similar_images_urls`) are Kindwise's own URLs.

## Errors

| Code | Error | HTTP | When |
| :--- | :--- | :---: | :--- |
| `PLANTE_4630_HEALTH_RECORD_NOT_FOUND` | `HealthRecordNotFoundError` | 404 | Feedback on a diagnosis that does not exist or belongs to another user. |

The routes here also return errors defined elsewhere:
- `PLANTE_4530_PLANT_NOT_FOUND` (garden: the plant does not exist, was removed or is another
  user's);
- `PLANTE_4250_DAILY_QUOTA_EXCEEDED` and `PLANTE_4251_SERVICE_DAILY_LIMIT_REACHED` (quota);
- `PLANTE_4121_TERMS_NOT_ACCEPTED` (identity: the terms in force not accepted);
- `PLANTE_4401_NOT_A_PLANT` (identification);
- `PLANTE_4001_INVALID_IMAGE`, `PLANTE_4003_IMAGE_TOO_LARGE`, `PLANTE_4031_USER_NOT_FOUND` and
  `PLANTE_5010_EXTERNAL_SERVICE_ERROR` (shared; Kindwise down or the circuit open, while Gemini
  down raises nothing).
