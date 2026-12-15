# Dataset and model

PlantE's long-term goal is an **open plant identification model trained on an open, anonymous
dataset of Brazilian home plants**. This page is the single place for that plan: why, where it
stands, where labels come from, the rules that turn raw samples into training data, and the steps
to a model.

What is recorded and how it stays anonymous is a module rule, in
[`src/modules/training/README.md`](../src/modules/training/README.md).

## Status (2026-12-01)

| Piece | State |
| :--- | :--- |
| Collection: an anonymous sample for every `/identify` and `/diagnose`, plus feedback | Built and tested |
| Label confidence engine | Designed (below), not built |
| Export (versioned batches and report) | Designed (below), not built |
| Model | Nothing yet; the steps are below |
| Permission to use the providers' answers and images | Asked of nobody yet ([provider-emails.md](decisions/provider-emails.md)) |

The service is capped at `PROVIDER_DAILY_LIMIT` paid calls a day (30 by default), so the dataset
grows by at most that many samples a day.

## Why

Identifying a plant from a photo is not new: PlantE's answers today come from Kindwise and
PlantNet. What does not exist is an **open** dataset of plants as people actually grow them in
Brazil, in backyards and on balconies, under Brazilian light, built so that no sample can be traced
back to a person. The providers' catalogs are the base; the edge is the user's real photo. A model
trained on it starts weaker than the commercial services and gains specificity over time. What they
are not is open, simple and Brazilian.

It is a research project first (a natural fit for Latinoware), not a product feature.

## The providers are a bridge

- Kindwise and PlantNet keep answering users. They are what gives the app value today and what
  brings photos into the dataset. Kindwise is also the only source of health diagnoses.
- Their answers are **signals, not truth**, and may not be usable as labels at all (Kindwise's
  T&C 17.3.3, below).
- A model of our own joins the consensus as a third provider once it is shown to be as good on the
  species that matter, and replaces a paid provider only if it is better.

## Where labels can come from

| Source | Status | Notes |
| :--- | :--- | :--- |
| Kindwise's answers | **Blocked** until Kindwise answers | 17.3.3 may forbid training an identifier on them. The central question of the email. |
| PlantNet's answers | Pending PlantNet's answer | A research consortium; likely friendlier to an open dataset. |
| User feedback | Available | `correct`/`wrong`/`unsure`, a species suggestion, and implicit signals (added to garden, removal reason). A signal, never confirmation on its own. |
| Providers' reference images | Stored, **not exported** | Kindwise's: 17.4.1 limits them to answering the user. PlantNet's: CC BY / CC BY-SA, pending the ShareAlike question. |
| Open datasets (iNaturalist, GBIF, Pl@ntNet-300K) | Available, per image license | Filter by license (table below). |
| A hand-reviewed reference set | To build | Needed to measure everything else. |

## Terms of use

Read on 2026-10-19. This is our reading, not legal advice; that is why we ask.

| Source | What it says | For the dataset |
| :--- | :--- | :--- |
| Kindwise ([API T&C, v3](https://www.kindwise.com/terms-and-conditions)) | 17.3.3: the client may not use the services to develop their own system "based on the same principle". 17.4.1: photos in the `Output` (the similar images) only to process the answer for the end user. 17.6: other license terms can be agreed. | Similar images do **not** go into the export. Using the answers as labels also runs into 17.3.3: **ask first**. |
| Kindwise, on the photos we send | 17.5: a non-exclusive, irrevocable license to use our users' photos for machine learning and redistribute them under CC BY-SA 4.0 (faces blurred); 20.3/20.4: third-party data anonymized after 6 months. | Goes into the consent text: the photo goes to providers that may use it. |
| PlantNet ([API images](https://my.plantnet.org/doc/references/using-images), [API agreement v4](https://my.plantnet.org/documents/agreement_PlantNet_API_english_v4.pdf)) | Images under CC BY, CC BY-SA or public domain; internal and commercial use allowed with source and author; any other use needs CIRAD's written consent. Nothing explicit about training. | Candidates, with license and author per image. ShareAlike on a trained model is a gray area: **ask**. Also check the terms of the free plan we use. |
| [Pl@ntNet-300K v2](https://zenodo.org/records/10419064) | Research dataset; license per image: CC BY-SA, CC BY-NC or CC BY-NC-SA. | Good for research; the NC images only while the model's use is non-commercial. |
| [iNaturalist (AWS Open Data)](https://registry.opendata.aws/inaturalist-open-data) | License per photo (CC0 to CC BY-NC). iNaturalist's terms forbid training AI **for commercial purposes** on their data. | Non-commercial research only, unless authorized. |
| [GBIF](https://techdocs.gbif.org/en/data-publishing/multimedia-publishing) | License per media item, set by the publisher (CC0, CC BY, CC BY-NC…). | Filter CC0 and CC BY per image. |

**Commercial use.** PlantE has no paid plan, and donations grant no quota
([funding-and-quota.md](decisions/funding-and-quota.md)). That is why the NC sources and
iNaturalist are usable. If usage is ever charged for, the model that serves the app becomes
commercial use and those sources leave it.

**Kindwise images already stored.** `/diagnose` rehosts the diseases' reference images with the
health sample (`reference_image_keys`), and `/identify` keeps the winning suggestion's images in the
catalog. Storing is not using: the export leaves them out until Kindwise answers. If the answer is
no, stop storing them with the health sample.

## Label confidence engine

Designed on 2026-10-19, not built. In the spirit of `ConsensusPolicy`: a pure, versioned, tested
class whose tests show the decision for each case. For each sample it decides a **tier**, the
**label** and the **reasons**. Confidence is never computed at write time: the engine weighs the raw
signals at export, so the weights can change without migrating data.

**Principle:** right data, even weak, is a gain; mislabeled data is a loss (it teaches the model to
be wrong). The tiers separate what is known to be right from what is not. When in doubt, more
certainty and less volume.

**v1 scope:** identification only. Health later (little signal today, a single provider).

**Tiers:** `trusted`, `review`, `out` and `reference` (reference images, below). Training starts
with `trusted` + `reference`, within what the terms allow.

**v1 rules**, in order (the first that matches decides):

| # | Rule | Tier |
| :---: | :--- | :--- |
| 1 | A provider says it is probably not a plant (`is_plant` < 0.5) | out |
| 2 | The user's latest label vote is `wrong` or `removed_misidentified` | out (their suggestion becomes a **candidate**) |
| 3 | A species with fewer than N samples in the batch (N = 10 to start, a parameter) | out (long tail) |
| 4 | Exact agreement, no `low_confidence`, no negative vote | trusted |
| 5 | Latest vote `correct` **and** confidence ≥ 85% | trusted |
| 6 | Everything else (partial consensus, a single provider, `low_confidence`, `unsure`) | review |

- **The latest vote counts:** only the owner votes, so conflicting votes are the same person
  changing their mind.
- **An implicit signal never promotes on its own** (garden, continued care, removal reason).
- **`correct` does not rescue low confidence:** the user is not a botanist; their confirmation
  only confirms what the providers already found likely.
- Identifications below 60% and photos vetoed as "not a plant" never reach the dataset (the
  request fails before writing).

If Kindwise says no to 17.3.3, rules 4 and 5 lose their main input, and `trusted` has to come from
PlantNet, the reference set and the open datasets instead.

### Reference images as labeled data

- Every image a provider sends with a suggestion is an example **of that suggestion's species**,
  whether or not the suggestion matches the user's photo. A blurry photo of a grass with
  suggestions succulent, palm, sunflower and passion fruit: the grass stays out; the four images go
  in, each labeled with its own suggestion.
- They are not certain (community-validated observations, the providers' databases), but far more
  reliable than a guess: they sit in the `reference` tier and only leave for licensing or
  duplication.
- **License and author per image are required.** Without a recorded license, an image does not go
  in. Today the adapter reads `license_name` and drops it, and only the winning suggestion's images
  are kept (downloaded during the request). The plan: keep URL + license of every image, per
  suggestion, in the sample's signals (cheap); download only at export, at no cost to `/identify`;
  remove duplicates (the same image comes back in many queries).
- **Open sources as adapters** (long term): a reference-source port, one adapter per source
  (GBIF, iNaturalist, Pl@ntNet-300K), each image with license and author. The dataset is born
  legally clean, and the report shows each image's origin.

## Export

The database keeps the raw material (samples and events); training needs a ready folder. The
export is a command (not a route), run when it is time to train, that:

1. reads samples and events;
2. runs each one through the engine (tier, label, reasons);
3. copies the images that go in (downloading the reference ones, deduplicated);
4. writes `samples.jsonl` (photo → label, tier, reasons, rules version) and the list of photos;
5. generates the batch report (*datasheet*): counts by tier, reason, species, state and source,
   plus the candidates the users suggested.

Each export is versioned: a new rule makes a new batch from the same stock, without migrating data.

**Safeguards:**

- a raw sample is never deleted: a mistake only changes its tier in the next batch;
- a hand-reviewed reference set (~200 samples) measures the precision of the `trusted` tier before
  any rule is loosened (format to decide: a spreadsheet, or a review page with the photo, the label
  and right/wrong/unsure buttons, which doubles as a demo);
- the state comes from the ~11 km grid with an offline base of state borders (no geocoding at
  request time, no third-party service); without GPS, the profile's state counts.

Deep analysis (Gemini), if it becomes a signal, comes in here too.

## Model roadmap

Each step answers a question before the next one costs anything. Steps 1 and 2 need real photos,
so they start once the site is live.

1. **Evaluation set.** The ~30 species most common in Brazilian homes, with ~10 real photos each and
   a hand-checked label. Without it no model can be compared with anything.
2. **Existing open models, no training.** Run the evaluation set through models that are already
   published: the weights released with Pl@ntNet-300K and species classifiers such as BioCLIP
   (check each license). If one already does well on these species, training may not be needed.
3. **Fine-tuning.** Only if step 2 falls short: fine-tune a pretrained vision model on iNaturalist
   (research grade) and GBIF images filtered by license (CC0, CC BY) and by the species list, plus
   the dataset's own photos once their labels are cleared (above). This fits a free Colab GPU.
4. **Third provider.** If the model matches a commercial service on those species, it joins the
   consensus. That comparison is the research question: *can an open model, trained on open data
   and anonymous home photos, identify the most common Brazilian house plants as well as a
   commercial service?*

## Open questions

- Kindwise: may their answers be used as labels (17.3.3)? Is there a research license (17.6) or an
  academic credit program?
- PlantNet: may their images train an open model, and what does ShareAlike mean for a dataset and
  for model weights? Which terms apply to the free plan?
- Does the published dataset include the user photos themselves, or only derived data? (The
  consent text must say which.)
- Health: when is there enough signal to extend the engine past identification?
