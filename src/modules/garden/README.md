# garden

## Purpose

The plants the user grows (the "garden"): adding one from an identification, listing, details,
watering, the streak of on-time waterings, and removing it from the garden.

Out of scope:
- what the plant is (identification) and its species (catalog, through `ISpeciesRegistry`);
- the plant limit of the quota (quota, through `IGardenQuota`);
- the plant's health (health), which reads the plant through `IPlantLookup`.

## Public API

`src.modules.garden` exports domain only:

- **`IPlantLookup`**: `get_for_user(user_plant_id, user_id)` returns the `UserPlant` or raises
  `PlantNotFoundError` (it does not exist, was removed from the garden or belongs to another user).
  Reads inside the caller's transaction, if any. Health uses it to diagnose and to list the
  history.
- **Types:** `UserPlant`, `UserPlantId`, `PlantNotFoundError` and the events
  `PlantAddedToGardenEvent`, `PlantWateredEvent` and `StreakBrokenEvent` (nobody consumes them yet;
  achievements will).

The composition builds the module through:
- `container` (`GardenContainer`);
- `api` (the `/garden` and `/plants/{id}` routes, in a single router);
- `workers` (the `garden.break_missed_streaks` task; scheduling it in beat is the composition's
  job).

The lookup's test double lives in `tests/fakes.py` (`FakePlantLookup`), with the in-memory ports
and the plant factories of the tests here.

## Decisions

- **A plant only enters the garden from an identification** (`POST /garden` with
  `identification_id`, read through `IIdentificationLookup`): that is where a `UserPlant` is born.
  Repeating it with the same identification returns the existing plant, with no new signal or
  event.
- **The plant's photo is the identification's** (`primary_image_key`, the stored key). Listing,
  details and adding answer `primary_image_url`, a signed link that expires (images rule in
  `src/shared/README.md`).
  - The quota's limit counts **active** plants (`count_by_user`; no stored counter).
  - Adding records an implicit positive signal (`added_to_garden`) on the identification's
    training sample.
- **Watering and streak** (`CareSchedule`, `Streak`):
  - The due date is a **day on the local calendar** (`LocalCalendar`, time zone in
    `LOCAL_TIMEZONE`, default `America/Sao_Paulo`), not an instant.
  - The window runs from 1 day before to 1 day after the due date. Before it, watering is refused
    (`PLANTE_4540`); within it, the streak goes up by 1; after it, watering is accepted but the
    streak restarts at 1.
  - One watering a day. The first watering (no due date yet) counts on any day. Each watering
    sets the next due date (watering day + a 7-day interval).
- **Daily cron** `garden.break_missed_streaks` (beat, 03:00 local time): resets the streak of the
  plants whose whole window has passed and publishes `StreakBrokenEvent`. Running it again on the
  same day breaks nothing more. The task runs in the worker's container
  (`src/bootstrap/worker.py`), which closes the connections at the end of each task.
- **Removing from the garden is a soft delete** and, by itself, **does not reject the
  identification** (the plant may have died or been given away). The reason is optional:
  `DELETE /garden/{id}?reason=died|gave_away|misidentified|other`.
  - Without a reason, the dataset does not change.
  - With one, it becomes implicit feedback on the identification's sample, in the same
    transaction. Only `misidentified` votes (`WRONG`); the others go in as `UNSURE`, which for
    these origins means "an event with no vote".
  - If the identification no longer exists, the plant is removed anyway and the signal is only
    logged.
- **`/garden` and `/plants` in the same module and router** (`router` includes both, in that
  order): the plant detail belongs to the garden; the `/plants` prefix stays only for the API
  contract.
- **Another user's plant is a 404, never a 403** (the API does not tell "does not exist" from "is
  not yours").

## Errors

| Code | Error | HTTP | When |
| :--- | :--- | :---: | :--- |
| `PLANTE_4530_PLANT_NOT_FOUND` | `PlantNotFoundError` | 404 | The plant does not exist, was removed from the garden or belongs to another user. |
| `PLANTE_4540_NOT_READY_FOR_WATERING` | `PlantNotReadyForWateringError` | 409 | Watering before the window (due date − 1 day) or a second watering on the same day. `details`: `next_watering_on` (ISO). |

`PLANTE_4430_IDENTIFICATION_NOT_FOUND` (adding with an identification that does not exist or
belongs to another user) is identification's; `PLANTE_4220_PLANT_LIMIT_REACHED` is quota's.
