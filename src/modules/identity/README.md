# identity

## Purpose

Who the user is and how they get in: sign-up, email verification by code, login, the session
(JWT), changing email and password, and the profile's location.

Out of scope:
- the token quota (quota);
- achievements (achievements);
- authenticating the other modules' routes (`CurrentUserId`, in shared). Identity only issues and
  validates the tokens; the kernel asks for the owner through the `IAccessTokenVerifier` port,
  which `JwtTokenService` implements.

## Public API

`src.modules.identity` exports domain only:

- **`IUserDirectory`**: what other modules may know about the user without seeing the account
  (credentials and email stay here):
  - `region_of(user_id)`: the profile's country and state (identification and health save the
    region with the training sample);
  - `ensure_exists(user_id)`: checks the account exists;
  - `ensure_accepted_terms(user_id)`: the user accepted the terms in force (before the photo goes
    out).

  They raise `UserNotFoundError` (from the kernel) for a missing account and read inside the
  caller's transaction, if any.
- **Types:** `UserLocation`, the `UserRegisteredEvent` event and the `TermsNotAcceptedError` error.

The composition builds the module through:
- `container` (`IdentityContainer`);
- `api` (the routes `/auth/*`, `/terms` and `/profile/email|password|location|terms`);
- `workers` (the `notification.send_verification_email` task and the event → task route,
  `route_event`).

The directory's test double lives in `tests/fakes.py` (`FakeUserDirectory`), with the in-memory
ports of the tests here.

## Decisions

- **Account:**
  - Every user is born `pending_verification` (or already verified, with verification off; see
    below). Sign-up creates nothing in `quotas`: a user with no row there has the `standard` quota.
  - Email in canonical form (`normalize_email`: trimmed, lowercase) on sign-up, login and change.
    The database enforces it with the `ck_users_email_normalized` CHECK.
  - **Strong password** (`PasswordPolicy`: 8+ characters, one uppercase letter, one digit) on
    sign-up and change. At most 72 bytes (bcrypt's limit; an accented letter counts as 2): a
    longer one is refused on sign-up and change, and simply does not match on login.
  - **Permanent deletion** (`DELETE /profile`, password in the body, never in the query): no soft
    delete, because keeping the email of someone who asked to leave is keeping personal data
    (LGPD).
    - The user's row goes, and the database takes the garden, identifications, diagnoses, quota
      and achievements with it (`CASCADE`). Training does not point to the user and stays.
    - The email is free at once: the same address can create a new account.
    - The refresh token is revoked; the access token dies on its own within minutes (and no
      longer finds the user).
    - Photos go after the commit (`IImageStorage.delete_user_images`, which deletes the user's
      prefix). If storage fails, the account goes anyway and the log
      `account.photos_not_deleted` says which prefix to clean by hand.
    - Photos go before the refresh is revoked: with Redis down, the session stays (logged as
      `account.session_not_revoked`), but the photos never do.
- **Verification code:** `PLA-XXX-C-XXX`, with a check digit. It lives 15 minutes in Redis.
  - Every code email goes through the Celery task after the commit (sign-up, resend, email
    change), never inside the request: a mail outage is retried (3 times, with backoff) instead of
    answering a 500. The task first checks the account still waits for a code at that address
    (`User.awaits_code_at`), so a late one (a retry, a worker that was down) never mails the
    current code to an address the account moved on from.
  - A retry of the task reuses the code while it is valid: whichever email arrives carries the
    accepted code.
  - **Resend** (`POST /auth/resend-verification`, email + password): for an account that did not
    confirm in time. The password proves the address is the caller's, so the answer carries the
    `user_id` that `/auth/verify-email` asks for; a wrong password and an unknown email give the
    same 400 as the login. The task sends the active code again (a new one only after it
    expired), at most once a minute per account (`claim_send_slot`, SET NX in Redis): within that
    minute the answer is the same and no email goes out. A verified account, or verification off,
    gets no email. Rate limit: sensitive, by IP.
  - The same one-minute cooldown holds for the email change (`CODE_EMAIL_COOLDOWN_SECONDS`): a
    second `PATCH /profile/email` within it is a 429 (`PLANTE_4050`) and changes nothing.
  - **Attempts:** at most 5 per code (`MAX_CODE_ATTEMPTS`), counted in Redis before comparing, so
    parallel guesses do not get past it. The fifth wrong one discards the code and answers
    `PLANTE_4104` (as does any guess counted past the limit, even the right code): the client asks
    for a new code (resend, at most once a minute). After that, the old code is simply gone
    (`PLANTE_4101`, like an expired one). The digits come from `secrets`, not `random`.
- **Email verification can be off** (`EMAIL_VERIFICATION_REQUIRED=false`), while there is no
  provider to send the code:
  - the account is born verified and no code goes out (`UserRegisteredEvent.requires_verification`
    is false, so no task);
  - login does not refuse unverified accounts (the ones created while it was on get in);
  - an email change applies at once, with no code.
  - Accepted risks while it is off: someone can sign up (or change to) an address that is not
    theirs, which is fixed by hand; and throwaway accounts, held back by the captcha and the global
    daily cap.
- **Captcha on sign-up** (Cloudflare Turnstile; `TURNSTILE_SECRET_KEY`): the site's widget makes a
  single-use token (~5 min) that goes in the `/auth/register` body (`captcha_token`), and the API
  checks it with Cloudflare, sending the client's IP along. Not a separate endpoint: a bot would
  skip it. Only sign-up has it; login has the rate limit.
  - Checked before anything else (before the email-in-use check).
  - Without the secret key, the captcha is off (development, tests), and the log warns.
  - Cloudflare not answering is a 502 (`ExternalServiceError`), never a pass.
- **Terms (LGPD)** (`TERMS_VERSION`, `TERMS_URL`): the photos go to the identification providers
  (Kindwise may train on them and redistribute them under CC BY-SA 4.0, T&C 17.5) and become an
  anonymous training dataset; the user consents on sign-up, and the account keeps which version
  and when (`terms_version`, `terms_accepted_at`).
  - `GET /terms` (public): the version in force and the link to the text, which lives on the site.
  - Sign-up requires `accepted_terms_version` equal to the version in force.
  - A new version: `POST /profile/terms` accepts it. Until then **identification and diagnosis
    answer 403**, before the photo goes anywhere (`IUserDirectory.ensure_accepted_terms`). The
    rest of the app keeps working. Accounts from before this rule have no version and accept on
    their next use of the AI.
- **Email backends** (`EMAIL_BACKEND`): `log` (default) only writes the message to the log, codes
  included, so it is for development or for verification off; `smtp` is any provider (Resend,
  Brevo...), the standard library's client in a thread; `ses` is AWS. Same text in all
  (`adapters/email/messages.py`). Only the chosen one is built.
- **Tokens:** a 15-minute access token, a 30-day refresh token, one refresh per user (a new login
  ends the previous session). One session is a decision, not a limitation: sessions per device
  were discarded (`docs/decisions/discarded-ideas.md`).
  - The refresh **rotates**: each use returns a new one. Reusing a refresh already exchanged
    revokes the session (a sign of theft). Accepted side effect: an app retry also logs out.
  - Every token has a `jti`, so two issued in the same second are never equal.
  - **Changing the password or the email does not revoke the session** (decided 2026-12-01). With
    one session per user, rotation and reuse detection, a stolen refresh already dies: whoever
    uses the old token after the other rotated it revokes the session, and any new login replaces
    the refresh. Changing the password needs the app active, which refreshes and triggers that.
    Revoking would only log the user out right after the change.
  - **Logout revokes only the refresh.** The access token is a stateless JWT and holds until it
    expires (15 minutes at most). A blocklist in Redis would cost a lookup per request to cover a
    short window.
- **Email change** (`PATCH /profile/email`): the new address stays pending (`pending_email`) and
  receives a code; the current email keeps working.
  - Each change saves a new code before the task emails it: a code sent earlier (to the sign-up
    address, or to another change) must not confirm this address.
  - `POST /auth/verify-email` with that code confirms the change.
  - If another account took the address meanwhile, 409.
- **Tasks without the root container.** The task receives its dependencies by wiring
  (`Provide[IdentityContainer.x]`); the composition wires the container
  (`src/bootstrap/wiring.py`), and tests can pass them directly.
- **Normalized state.** `UserLocation` uppercases the abbreviation ("sp" → "SP") and capitalizes
  the name except for connectives ("rio grande do sul" → "Rio Grande do Sul"). `title()` used to
  turn "SP" into "Sp", including in the region sent to training.

## Errors

| Code | Error | HTTP | When |
| :--- | :--- | :---: | :--- |
| `PLANTE_4100_WEAK_PASSWORD` | `WeakPasswordError` | 400 | A password (sign-up or change) outside `PasswordPolicy`, or a new password equal to the current one. |
| `PLANTE_4101_INVALID_VERIFICATION_CODE` | `InvalidVerificationCodeError` | 400 | A code in the wrong format, expired or different from the one sent. |
| `PLANTE_4102_WRONG_CREDENTIALS` | `InvalidCredentialsError` | 400 | Login with a wrong email or password (the same answer for both), or a wrong current password when changing email or password. Not a 401: the session is still valid. |
| `PLANTE_4103_CAPTCHA_FAILED` | `CaptchaFailedError` | 400 | Sign-up without a captcha token, or with one that is invalid, expired or already used (with the captcha on). Checked first: a bot cannot even learn whether the email exists. |
| `PLANTE_4104_TOO_MANY_CODE_ATTEMPTS` | `TooManyCodeAttemptsError` | 400 | The fifth wrong attempt on the same code (or any past the limit, even the right one): the code was discarded; ask for another (`POST /auth/resend-verification`, or the email change again). |
| `PLANTE_4120_EMAIL_NOT_VERIFIED` | `EmailNotVerifiedError` | 403 | Login with the right password, but the email is not verified yet. |
| `PLANTE_4121_TERMS_NOT_ACCEPTED` | `TermsNotAcceptedError` | 403 | Sign-up without accepting the terms in force, accepting another version (`POST /profile/terms`), or identification/diagnosis by someone who has not accepted the current one. `details`: `current_version`. |
| `PLANTE_4140_EMAIL_ALREADY_IN_USE` | `EmailAlreadyInUseError` | 409 | The email is already used by another account (sign-up or email change). |

A missing, invalid or expired token (refresh included) answers `PLANTE_4010_UNAUTHORIZED`, and a
missing account answers `PLANTE_4031_USER_NOT_FOUND` (kernel errors).
