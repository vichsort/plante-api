# catalog

## Purpose

What is known about the species: taxonomy, common names, care and nutritional data, and the
providers' reference images (not the users' photos). It knows nothing about users.

## Public API

`src.modules.catalog` exports domain only:

- **`ISpeciesRegistry`**: the catalog for the other modules. It:
  - finds or creates the species a provider pointed to;
  - saves reference images;
  - looks a species up by name or ID.

  Writes run **inside the caller's transaction**; reads also work outside one.
- **`ISpeciesEnricher`**: enrichment by a language model (Gemini), with `EnrichmentResult` and
  `NutritionalEnrichmentResult`.
- **Entities and types:** `PlantSpecies`, `PlantReferenceImage`, `ImageSource`,
  `PlantNutritional`, the species enums and the IDs.

The composition builds the module through `src.modules.catalog.container`. The registry's test
double lives in `tests/fakes.py`.

## Decisions

- **The Gemini port is split (ISP).** Species enrichment lives here (`adapters/gemini`); the
  diagnosis add-on belongs to health (`IHealthEnricher`). The common HTTP client is in `shared`.
- **No JOIN from outside.** The plant detail (garden) asks `ISpeciesRegistry` for the species
  instead of joining `plant_species`. Two queries instead of one, and the table stays this
  module's alone.
- **Paid enrichment (deep analysis) does not live here.** It charges the user's tokens, and catalog
  is a base module that cannot depend on quota. The old use case (no route, threw Gemini's answer
  away and charged anyway) was removed; when the feature is designed, its use case is born in the
  module of the screen that offers it and uses `ISpeciesEnricher` from here.
- **Unused today:** `ISpeciesEnricher.enrich_nutritional`, `PlantNutritional` and its repository.
  Whether deep analysis ships is decided after `v0.2.0`.

## Errors

The module defines no errors. It has no route: `/identify` creates the species, and the plant
detail tolerates a missing one. A provider that cannot recognize the plant is an identification
error (`LowConfidenceError`, `NotAPlantError`). The 4330 code comes back with a catalog route.
