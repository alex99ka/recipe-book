# Spec: recipe book Android app, with accounts, households and friends

Status: **approved** (2026-10-15). Phase 1 built and tested; deploy steps in `docs/phase1-deploy.md`.

## Goal

Turn the recipe book into an Android app that family and friends use from
anywhere, built like the to-do app:

1. **Accounts**: sign in once with Google, then unlock with a **fingerprint**.
2. **Households**: several accounts share one book, using the same households as
   the to-do app.
3. **Friends**: send a friend a recipe, which lands in their book as their own copy.
4. **App plumbing like todo-shopping**: background (in-app) updates, semantic
   version numbers with a changelog, push notifications, signed APK releases on
   GitHub.

TRMNL panels and the Note 10 relay are **out of scope for now** (no hardware at
hand). `deploy/friend-phone` stays in the repo for later, and the design below
keeps room for panels (section 7).

## Decisions taken

| Question | Decision | Why |
|---|---|---|
| App shape | **A separate app** (`com.alex99ka.recipes`) with the to-do app's stack: Ionic 9, Angular 22, Capacitor 8, Hebrew RTL | Own icon and install. Auth, updater, push and the release workflow are copied from todo-shopping rather than reinvented. |
| Accounts and households | **The to-do app's Firebase project** (`alex-todo-shopping`). The recipe app is a second Android app in it. | Same Google account and the same household in both apps. Invites, joining and leaving stay in the to-do app. |
| Backend | **The existing recipe server (FastAPI on the Pi)** gains a JSON API, `/api/v1`. Mealie stays a private backend. | The Hebrew translation, rendering, pricing and Mealie logic already live there. |
| Reaching the Pi from anywhere | **Tailscale Funnel**, exposing **only `/api/v1`** | Free, no domain to buy. Mealie, Portainer and HA stay LAN-only. |
| Using it on a PC | **The same Ionic app, also built for the web** and hosted on Firebase Hosting (`alex-recipe-book.web.app`, a second site in the same project), like the to-do app | One codebase for phone and PC. The Jinja web pages are **retired** once the app covers them. |
| Where the code lives | **One public repo**, `alex99ka/recipe-book-app`, like todo-shopping | The updater reads its releases without a token. There are no secrets in it, and that is enforced by checks (section 1). |
| Send a recipe | **A copy into the friend's book**, plus a push | The copy is theirs to keep, edit or delete. |
| Recipe ownership | **A table in the recipe server's Postgres**. Mealie stays one group. | No Mealie users to provision, and Mealie is never exposed. |

## Architecture

```
Recipe app (Android, Capacitor)
  |-- Firebase Auth (Google)  --> ID token
  |-- HTTPS /api/v1/*  Authorization: Bearer <ID token>
  v
Tailscale Funnel (https://pi5-home-server.<tailnet>.ts.net)
  v
recipe-server :8001 (Pi)
  |-- firebase-admin: verify ID token; read households (Firestore, read-only); send FCM
  |-- Postgres: books, ownership, friends, inbox, push tokens, per-book settings
  '-- Mealie (Docker network only)

GitHub Releases (public repo)  --> APK + www.zip + SHA256SUMS --> in-app updates
```

## 1. The Android app

**Repository**: `alex99ka/recipe-book-app`, **public**. Code, CI and releases
(APK, `www.zip`, `SHA256SUMS`) all live there, as with todo-shopping. The updater
reads `releases/latest` without a token, which only works on a public repo.

**No secrets in the repo or the releases.** The source and what ships (the APK,
`www.zip` and the web build) contains only values that are public by design: the Firebase web config,
`google-services.json` and the API's Funnel URL. All access is enforced by the
server (ID token plus allowlist), never by something hidden in the app. Guards:
- `gitleaks` runs on the full history before the repo is first made public, then
  in CI on every push, and blocks a merge on a finding.
- `.gitignore` covers `.env*`, `*.jks`, `*.keystore`, `service-account*.json` and
  `google-services.json` is the only JSON config committed.
- Before publishing, the release job unzips the APK and `www.zip` and fails if it
  finds anything key-shaped beyond the known Firebase API key: `sk-ant-`,
  `-----BEGIN`, `"private_key"`, `ghp_`/`github_pat_`, service-account JSON,
  `.env` or `.jks`/`.keystore` files.
- The keystore and the Firebase Hosting deploy key live
  only in GitHub secrets and `~/.keystores`, as for todo-shopping.

The app holds no cookbook content. Recipes come from the server after login.

**Web build for the PC.** The same app runs in a browser (`ng build` to Firebase
Hosting). On the web the fingerprint lock and share-to-app are off, Google sign-in
uses a popup, and the service worker handles updates, as in the to-do app.

**Copied from todo-shopping, adapted:**
- `AuthService`: `@capacitor-firebase/authentication` with `skipNativeAuth`, then
  the JS SDK session. A new Android app in the same Firebase project gets its own
  `google-services.json`, with the release and debug SHA fingerprints added.
- `UpdateService`: `@capgo/capacitor-updater` without Capgo's cloud. It downloads
  `www.zip` from the latest release, checks the SHA-256, and applies it on the next
  start. A MAJOR version bump offers the new APK instead.
- Version numbering: SemVer and `CHANGELOG.md` (Keep a Changelog). MAJOR means
  native changes. Settings shows the version and has a "check for updates" button.
- `.github/workflows/ci.yml` and `release.yml`, with the keystore as a GitHub
  secret, decoded in an isolated job (same layout as todo-shopping).
- Push: `@capacitor-firebase/messaging`. Tapping a push opens the recipe it is
  about.

**New in this app:**
- **Fingerprint lock** (`@aparajita/capacitor-biometric-auth`). After the first
  Google sign-in, the app asks for the fingerprint (or the device PIN as fallback)
  on cold start and after 5 minutes in the background. It locks the app, so the
  Firebase session never has to be re-entered. It's on by default and can be
  switched off in Settings. (The to-do app doesn't have this. The same service can
  be copied back there.)
- **Screens**, matching what the web pages do today:
  - home: cookbooks, recently added, search
  - cookbook
  - recipe: Hebrew, servings scaling, cost, rating, "add to shopping list"
  - add: URL, video link, or by hand
  - edit, including photo and prices
  - inbox
  - friends
  - settings: household switcher, fingerprint, notifications, version and update
- **Share to the app**: share a web page or video link from Chrome or YouTube to
  "ספר מתכונים", and it imports it (`send-intent` plugin, Android only).
- **Offline reading**: recipes already opened are cached on the device, so the
  kitchen works without signal. Adding and editing need the connection.
- **Add to shopping list** keeps the current contract: it opens
  `https://alex-todo-shopping.web.app/import#<json>`, and the installed to-do app
  takes it.

## 2. Server API (`/api/v1`)

- **Auth**: every call carries `Authorization: Bearer <Firebase ID token>`, checked
  with `firebase_admin.auth.verify_id_token(check_revoked=True)`. Results are
  cached per token until it expires (about 1 hour). There are no cookies, so CSRF
  does not apply. CORS allows only the Capacitor origin (`https://localhost`) and the web app's
  origin (`https://alex-recipe-book.web.app`).
- **Who may use it**: allowlisted users only, because every new recipe costs a
  Claude API call. A user is allowed if they belong to a household, came through
  a friend invite, or are listed in `ADMIN_UIDS`. Anyone else gets 403 with "ask
  whoever invited you for a link".
- **Endpoints, first pass**:
  - `GET /me`: profile, books, current book
  - `GET /books/{book}/recipes?q=&cookbook=`
  - `GET|PUT|DELETE /recipes/{id}`
  - `POST /recipes` (by URL, video or name), which returns 202 while it translates.
    A push follows when the translation is ready.
  - `POST /recipes/{id}/photo`
  - `PUT /recipes/{id}/rating`
  - `GET|PUT /recipes/{id}/prices`
  - `POST /recipes/{id}/send`
  - `GET /inbox`, `POST /inbox/{id}/keep|discard`
  - `GET /friends`, `POST /friends/invites`, `POST /friends/invites/{token}/accept`,
    `DELETE /friends/{uid}`
  - `PUT /push-token`
- Recipe ids are Mealie's recipe ids, not slugs, because ids survive a rename. A
  recipe outside the caller's books returns **404**.
- **Rate limits** per user on `POST /recipes` (yt-dlp and Claude) and on the invite
  endpoints. A per-book cap of `MAX_TRANSLATIONS_PER_BOOK_PER_MONTH` (default 100),
  with admins exempt.
- **Tests**: pytest for book isolation (user A can't read, change, delete or send
  B's recipe by id), the allowlist, invite expiry and reuse, the rate limits, and
  that Funnel requests to anything outside `/api/v1` are refused.

## 3. Households and books

- **Source of truth**: Firestore `households/{id}` (`memberUids`, `ownerUid`,
  `createdAt`), read with the Admin SDK and never written.
- **Book key**: `household:<id>:<createdAt>`. It is bound to `createdAt` like the
  to-do rules, so a household recreated under a deleted one's id doesn't inherit
  its book. A user with no household gets `user:<uid>`. A user in several
  households switches books in Settings.
- **New Postgres tables** (built in phase 1, see `server/books.py`):
  - `books(book_key PK, kind, title, created_at)`
  - `book_recipes(recipe_id PK, slug, book_key, added_by_uid, added_at, copied_from)`
  - `book_usage(book_key, month, creates)` for the monthly cap
  - `app_users(uid, email, name, invited_by, ...)`
  - `prices`, `ratings` and `translations` stay as they are. They are keyed by
    recipe, and each recipe is in exactly one book (a copy is a new recipe), so
    they are already per book.
  - The panel's global `state` stays global until panels arrive. `book_state`
    is added then (section 7).
- **Cookbooks**: the hard-coded registry in `cookbooks.py` (your PDF books)
  belongs to your book. Other books show their own Mealie tags as cookbooks,
  plus "מתכונים מהאינטרנט".
- **Migration script** (`server/migrate_books.py`): assigns every existing Mealie
  recipe to your household's book and records that book as the home for recipes
  added outside the app (the LAN pages, Mealie). The LAN pages keep working until
  the app replaces them at the end of phase 2.

## 4. Friends and sending

- **Friendship** is between accounts and works both ways:
  `friendships(uid_a, uid_b, created_at)` with `uid_a < uid_b`.
- **Invite**: "add a friend" makes a link
  (`https://alex-recipe-book.web.app/invite/<token>`, built 2026-10-15). It is 128
  bits random, stored only as its SHA-256, valid 7 days and single use. It opens
  the web app, which signs the friend in with Google and accepts; the page then
  links to the APK release. (An Android App Link that opens the installed app
  instead is left for later.)
  Accepting also allowlists the friend. There is no search by email, so accounts
  can't be enumerated.
- **Send**: the server
  1. duplicates the Mealie recipe with its photo (`POST /api/recipes/{slug}/duplicate`),
  2. copies the Hebrew translation row, so the friend's copy costs no API call,
  3. records it in the friend's current book (`copied_from` = the original),
  4. adds an inbox row,
  5. pushes "Alex sent you: <title>".

  In the inbox, "Keep" leaves the copy and "Discard" deletes it.

## 5. Notifications

- FCM through the same Firebase project. **Tokens are stored in the recipe
  server's Postgres** (`push_tokens(uid, token, updated_at)`), not in Firestore
  `users/{uid}/tokens`. This way the to-do notifier never pushes to-do messages
  to the recipe app, and the to-do rules stay untouched.
- Events:
  - a recipe was received from a friend
  - an imported recipe finished translating
  - a household member added a recipe (optional, can be switched off in Settings)
  - a new app version is out (the server checks GitHub hourly, as the notifier does)
- Tokens FCM reports as dead are deleted.
- The service account `recipe-server@alex-todo-shopping` gets
  `roles/datastore.viewer` and `roles/firebasecloudmessaging.admin`, and nothing
  else.

## 6. Phases

| Phase | Delivers | Needs from you |
|---|---|---|
| 1 | Server: `/api/v1` with auth, books and the migration. Funnel on the Pi. pytest suite. | Service account key, `tailscale funnel` on the Pi |
| 2 | App MVP for Android and the web: login, fingerprint lock, home, cookbook, recipe, add, edit, settings, version and in-app updates, release workflow with secret checks, first APK, web app on Firebase Hosting. Retire the Jinja pages. | The GitHub repo, keystore, register the Android app and the Hosting site in Firebase |
| 3 | Friends: invite links, send/copy, inbox, pushes | Nothing |
| 4 | Share-to-app import, offline cache, household-member pushes | Nothing |
| later | TRMNL panels: device keys per book, Note 10 relay (`8001 -> 8001`) | The panel and the phone |

## 7. Room left for the panels

When a panel arrives, the panel state moves into a per-book `book_state` table, and it gets
`devices(device_key PK, book_key, name, last_seen_at)` and `?k=<key>` on
`/device/*` (LAN and tailnet only, refused over Funnel). The friend-instance
compose in `deploy/recipe-server-friend` is then no longer needed.

## Settled questions (2026-10-15)

1. One public repo for code and releases, with secret checks in CI and before
   every release.
2. The Jinja pages are retired. The PC uses the web build of the same app.
3. The name under the icon is "ספר מתכונים".
4. **The book's own cookbooks** (2026-10-15): people make cookbooks in the app
   (`collections`, `collection_recipes`). They belong to the book, so the whole
   household shares them, and a recipe can be in any number of them. A recipe
   joins one from the recipe screen or while it is being added. The scanned
   cookbooks (`cookbooks.py`, tag-based) stay as they are.
5. **Sharing a cookbook** (phase 3, with friends): sends a **copy** of the
   cookbook and all its recipes, Hebrew included, into the friend's book, the
   same way a single recipe is sent. Later changes don't follow it.
6. Recipes from TikTok get a button at the top of the recipe that opens the video.
