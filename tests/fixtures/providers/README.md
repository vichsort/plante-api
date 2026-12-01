# Real answers from the AI providers

Captured on 2026-10-14 against the real APIs (Kindwise `plant.id/api/v3`, PlantNet
`v2/identify/all`), with the public Wikimedia Commons images `Monstera_deliciosa3.jpg` and
`Cat_November_2010-1a.jpg`. Removed: Kindwise's `access_token` and the uploaded image
(`input.images`); PlantNet's image hash (`query.images`).

| File | Request | Answer |
|---|---|---|
| `kindwise/identification_monstera.json` | a Monstera photo | 201, `is_plant.binary: true` |
| `kindwise/identification_cat.json` | a cat photo | 201, `is_plant.binary: false`, suggests "Magnolia kobus" 6% |
| `kindwise/health_assessment_cat.json` | a cat photo | 201, `is_plant.binary: false`, suggests "Lepidoptera" |
| `plantnet/identify_monstera.json` | multipart, Monstera | 200, Monstera deliciosa 85.8% |
| `plantnet/identify_cat_404.json` | multipart, cat | 404 `Species not found` |
| `plantnet/identify_invalid_file_400.json` | multipart, random bytes | 400 `Unsupported file type` |
| `plantnet/identify_json_body_415.json` | JSON with base64 (the adapter's old format) | 415 |

Answers seen only as text (not saved as files):
- Kindwise 400 for bytes that are not an image: `Invalid image data` (identification and
  health_assessment).
- Kindwise 400 for a payload without `images`: `Images have to be list of base64 strings`;
  `images` with the wrong type → a 500 HTML page.
- PlantNet 400 for invalid `organs`, or `organs` not matching `images` (our error, not the
  image's).
