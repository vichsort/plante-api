# training

## Purpose

The dataset that trains PlantE's own AI, built from identifications and diagnoses, **with no
personal data**. A hard requirement: the trained AI can never be tied to a person, and deleting a
plant or an account never removes training data.

Out of scope for now: the label confidence engine and the dataset export (designed in
`docs/dataset-and-model.md`). Both will live here.

## Public API

`src.modules.training` exports domain only:

- **`ITrainingRecorder`**: the only write port, for the other modules. It records identification
  samples, health samples and feedback, always **inside the caller's transaction**. Called
  outside a transaction, it raises instead of silently losing the write.
- **Entities:** `TrainingIdentificationSample`, `TrainingHealthSample`, `TrainingFeedback`.
- **Feedback target:** `IdentificationLabel` (with an optional species suggestion) and
  `HealthLabel`.
- **The dataset vocabulary**, which whoever produces the data imports from here:
  - provider signals (`IdentificationSignals`, `HealthSignals`, `SpeciesSuggestion`,
    `DiseaseSuggestion`);
  - origin (`IdentificationOrigin`, `IdentificationProvider`, `HealthSource`, `HealthSeverity`);
  - `TrainingLocation`, `month_of` and the IDs.

The composition builds the module through `src.modules.training.container`
(`TrainingContainer.recorder`). The recorder's test double lives in `tests/fakes.py`.

## Decisions

- **Split at write time.** Each `/identify` and `/diagnose` writes two things with no link back:

  | | User side (`identifications`, `user_plants`, `health_records`) | Training (`training_*`) |
  | :--- | :--- | :--- |
  | Owner | `user_id`; everything goes with the user (`CASCADE` FKs) | nobody; no `user_id`, no FK to user tables |
  | Photo | the user's (`identifications/…`) | its own copy, random key under `training/…`, never returned to the client |
  | Time | exact | only the month (`period`) and the feedback's day (`given_on`), both on the local calendar (`LocalCalendar`), not UTC; the tables do not use `AuditMixin` |
  | Place | — | the profile's state + a ~11 km grid (GPS to 1 decimal place), only if the client sent GPS |
  | Provider | — | filtered signals: suggestions and probabilities per provider, `is_plant`, consensus, model version |

  The link is **one-way**: the user side keeps `training_sample_id`; the sample never points
  back, and the link disappears when the user's data is deleted.
- **What never goes in:**
  - `user_id` or any user-side ID; exact GPS; the URL or key of the user's photo; EXIF;
  - from Kindwise: `access_token` (gives access to the photo in their API), `input` (echoes
    coordinates, photo URL and date/time), `custom_id` and timestamps;
  - from PlantNet: `query` and `remainingIdentificationRequests`.

  The provider adapters drop these fields when building the signals.
- **Feedback is a signal, not a confirmation.** Accumulated events, explicit (`correct | wrong |
  unsure` + suggestion) or implicit (`added_to_garden` and `removed_*`, the removal reason). The
  label's confidence is **not** computed at write time: the engine will weigh the raw signals at
  export, versioned, so the weights can change without migrating data.
- **Typed target** (`FeedbackTarget = IdentificationLabel | HealthLabel`):
  - it used to be two optional IDs and an `if` checking "exactly one", and a species suggestion
    was accepted even on health feedback;
  - now the type guarantees both, and a new target is one more type in the union;
  - the database did not change: the mapper translates the target into the columns.
- **No separate `feedback` module, and no generic use case.** Feedback only exists for the
  dataset. Checking that the identification (or diagnosis) belongs to the user is a rule of the
  module that owns the personal data. Each of those calls `ITrainingRecorder` after checking the
  owner.
- **The vocabulary lives here.** Signals, origin and severity describe the samples' format. If
  they stayed with the producers, this module would depend on identification and health.
- **Threat model:** the target is the dataset as an artifact (exported, used in training,
  shared). Whoever has production access can always cross data; that does not justify extra
  complexity.
- **Automatic guards:**
  - `tests/integration/test_training_tables.py`: columns in a closed list, FKs only between
    training tables, no exact timestamp;
  - `tests/integration/test_recorder.py`: writes only within the caller's transaction;
  - the provider adapter tests (`identification/tests/unit/test_kindwise_identifier.py`,
    `test_plantnet_identifier.py` and `health/tests/unit/test_kindwise_analyzer.py`): the
    providers' real answers do not leak echoed data into the signals;
  - `tests/integration/test_user_and_training_flow.py` (root): after deleting the user, training
    is intact, with nothing pointing to them.

- **The plan lives in [`docs/dataset-and-model.md`](../../../docs/dataset-and-model.md):** label
  sources, the providers' terms of use, the label confidence engine, the export and the model
  roadmap. This README keeps only what the module does today.

## Errors

The module defines no errors of its own. A write outside a transaction is a programming error
(`RuntimeError`), not an API error.
