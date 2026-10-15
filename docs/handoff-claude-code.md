# Handoff: recipe book app (written 2026-10-15)

Context for continuing in Claude Code. The earlier work happened in a cloud
session that could read and write files on the PC but could not run commands
on the PC or reach the Pi.

## Machines and projects

- **PC (Windows)**: `C:\claude projects\`
  - `cld\` is the recipe book: a FastAPI server in `server\`, Mealie, TRMNL
    ESPHome firmware in `firmware\`, deploy compose files in `deploy\`. It is a
    git repo.
  - `to do\` is todo-shopping (GitHub `alex99ka/todo-shopping`, public). Ionic 9,
    Angular 22, Capacitor 8, Firebase project `alex-todo-shopping` (Google
    sign-in, households, FCM), GitHub Releases plus a capgo in-app updater, and a
    Python notifier on the Pi in `~/todo-notifier`.
  - The Android SDK and adb are at `%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe`.
- **Raspberry Pi 5**: `ssh -i ~/.ssh/pi5 alex99ka@pi5-home-server.local`, LAN IP
  192.168.1.227. It runs in Docker:
  - Mealie on 9090 (compose in `~/docker/mealie`, network `mealie_default`)
  - recipe-server on 8001, with its own postgres `recipe-db`
  - Portainer on 9000, calmsense-backend on 8000, Pi-hole, Home Assistant
  - todo-notifier

  Where the cld checkout lives on the Pi is not known: find
  `deploy/recipe-server/docker-compose.yml`.

## Goal and decisions (full spec: `cld\docs\multi-user-spec.md`)

Turn the recipe book into an Android app called **"ספר מתכונים"**
(`com.alex99ka.recipes`), plus a web build for the PC, modelled on todo-shopping:
- One Google sign-in, then a **fingerprint lock**.
- In-app (background) updates from GitHub Releases, SemVer and a CHANGELOG,
  push notifications.
- **Households**: the to-do app's Firebase households. Each household has its own
  recipe book.
- **Friends**: invite links. "Send to a friend" copies the recipe, with its Hebrew
  translation, into the friend's book and pushes a notification.

Decisions:
- A separate app with the same stack as todo-shopping. It lives in **one public
  repo**, `alex99ka/recipe-book-app`. There must be no secrets in it: gitleaks
  in CI, a release-time scan of the APK and `www.zip`, and a gitignore for
  `.env`, keystores and service-account JSON.
- The backend is the existing recipe server, with a JSON API at `/api/v1`.
  Firebase ID tokens arrive as Bearer tokens. Mealie stays a private
  single-group backend, and ownership lives in Postgres.
- Public access is through **Tailscale Funnel exposing only `/api/v1`**. The Jinja
  web pages are retired at the end of phase 2, and the PC uses the web build
  (Firebase Hosting site `alex-recipe-book.web.app`).
- Push tokens are stored in the recipe server's Postgres, not Firestore, so the
  to-do notifier never pushes to the recipe app.
- **TRMNL panel and the old Note 10 relay are parked**: no hardware at hand. The
  files are kept: `deploy\friend-phone\` (ADB/Termux relay), `firmware\friend\`
  and `deploy\recipe-server-friend\`. The last one is superseded by multi-book.

## Status

**Phase 1 is committed (`f5c5b21`) and deployed on the Pi (2026-10-15):** 195
recipes migrated into household `בית` (`wvJT0AlaEMALyGPWBTIC`), and Funnel serves
only `https://pi5-home-server-ts.tail4f470e.ts.net/api/v1` (checked from the public
side). DB backup: `~/recipes-backup-2026-10-15.sql`. Files:
- New: `server\api.py`, `server\accounts.py`, `server\books.py`,
  `server\migrate_books.py`, `server\tests\conftest.py`,
  `server\tests\test_api.py`, `server\requirements-dev.txt`,
  `docs\phase1-deploy.md`, `docs\multi-user-spec.md`, this file.
- Changed:
  - `server\app.py`: two lines at the end, `import api` and `api.register(app)`.
  - `server\requirements.txt`: `+firebase-admin==7.7.0`.
  - `deploy\recipe-server\docker-compose.yml`: mounts `./service-account.json`
    and sets `GOOGLE_APPLICATION_CREDENTIALS`.
  - `.gitignore`: adds `deploy/*/service-account.json`.
- Also uncommitted from the earlier part of the session: `deploy\friend-phone\`,
  `deploy\recipe-server-friend\` and `firmware\friend\`.

Run `git status` / `git diff` first. Other edits may have happened in `cld`
meanwhile.

## Next steps

1. **Run the tests locally**:
   `TEST_DATABASE_URL=postgresql://... python -m pytest server/tests -q`.
   Then commit phase 1.
2. **Deploy phase 1 to the Pi** following `docs\phase1-deploy.md`:
   - service account `recipe-server@alex-todo-shopping` with
     `roles/datastore.viewer` and `roles/firebaseauth.viewer` (the second is
     needed because the token check looks for revoked sign-ins)
   - `ADMIN_UIDS=<Alex's Firebase uid>` in `deploy/recipe-server/.env`
   - back up the DB, then `docker compose up -d --build`
   - `migrate_books.py` dry run, then `--apply`
   - install Tailscale with `--accept-dns=false` (the Pi runs Pi-hole)
   - `tailscale funnel --bg --https=443 --set-path=/api/v1 http://127.0.0.1:8001/api/v1`

   **Unverified**: the exact `--set-path` behaviour (whether it strips the
   prefix). Check from outside that `/api/v1/health` gives `{"ok":true}`, and
   that `/` and `/settings` give 404. The server also refuses non-API paths that
   carry `Tailscale-Funnel-Request` or `X-Forwarded-*` headers.
3. **Phase 2 (the app)**:
   - scaffold `recipe-book-app` from todo-shopping: AuthService, UpdateService,
     FCM, release.yml and ci.yml, Hebrew RTL
   - add `@aparajita/capacitor-biometric-auth`
   - screens: home, cookbook, recipe, add, edit, settings
   - add a web build on Firebase Hosting
   - retire the Jinja pages (keep `/device/*`)

   Needs from Alex: create the GitHub repo, register the Android app and the
   Hosting site in Firebase, and a keystore (new, or reuse the to-do one).
4. Phase 3: friends, invites, send/copy, inbox, push. Phase 4: share-to-app,
   offline cache.

## Working preferences

- Alex wants every answer to start with a **TL;DR**.
- Changes on the Pi that touch networking, security, deletes, reboots or package
  upgrades: say what will happen and confirm first.
