# achievements

## Purpose

The user's achievements (badges): the badge catalog (`AchievementBadge`) and the list of the ones
the user unlocked (`GET /profile/achievements`).

Out of scope for now: the **rule that grants them**. It will consume the events the other modules
already publish (`PlantAddedToGardenEvent`, `PlantWateredEvent`, `StreakBrokenEvent`,
`PlantIdentifiedEvent`…), which nobody consumes today. The account and profile belong to
identity; the token quota to quota.

## Public API

`src.modules.achievements` exports domain only: `AchievementBadge` (the catalog, with each badge's
code, title, description and icon, and `from_code`) and `AchievementId`. No module uses it today,
and it uses none (top of the dependencies, next to health).

The composition builds the module through:
- `container` (`AchievementsContainer`);
- `api` (the `GET /profile/achievements` route).

## Decisions

- **A module of its own, not part of identity:** so identity does not become the god module of
  `User`.
- **`/profile` is only a URL prefix** (the app's "My profile" screen): the route here sits under
  it, tagged `profile`, like identity's. There is no "profile" module.
- **Read-only for now:** the repository only lists. The old `grant_badge` was removed unused;
  granting (and who generates the achievement ID) will be designed with the rule.
- **`AchievementBadge` stays** as the catalog even though no code uses it: it is the list of badges
  the granting rule will use. The route returns only the stored `badge_code`.
- **Today** nothing grants achievements, so the list is always empty (the e2e test pins this).
- **List order:** most recently unlocked first, ties broken by `badge_code`, so the order is
  stable.

## Errors

The module defines no errors. Its route only returns the common ones from shared (e.g.
`PLANTE_4010_UNAUTHORIZED` without a valid token); a user with no achievements gets an empty list.
