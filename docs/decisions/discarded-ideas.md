# Discarded ideas

Ideas that were weighed and left out. Do not propose them again without a new reason.

The removed code can be recovered from commit `6f2b3e3` (parent: `8107105`).

| Idea | Why it is out |
| :--- | :--- |
| **Push notifications (Firebase FCM)** | Far future. If it comes back, it is a `notifications` module (tokens per device, opt-in) reacting to garden events. |
| **Weather for Gemini (OpenMeteo)** | Doubtful value and hard to measure. |
| **Geocoding (Nominatim)** | Sends the user's GPS to a third party, and the public server allows 1 request per second. |
| **Reverse geocoding at request time** | The state only matters for training, and training already keeps the ~11 km grid; the export derives the state from it with an offline base of state borders. |
| **Sessions per device** | One session per user (one refresh token; a new login ends the previous one). See the identity README. |
