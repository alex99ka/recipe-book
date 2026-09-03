# TRMNL Hebrew Recipe Book

Battery-powered e-ink recipe display built from a TRMNL 7.5" (OG) DIY Kit,
self-hosted on a Raspberry Pi 5 (no TRMNL cloud/subscription needed).
Full architecture and rationale: see the plan at
`C:\Users\User\.claude\plans\i-want-to-use-piped-hartmanis.md`.

## Layout

- `firmware/` — Arduino sketch for the XIAO ESP32-S3 (wake on button, fetch
  bitmap, draw, sleep). Deliberately minimal.
- `server/` — FastAPI app that runs on the Pi: Hebrew RTL recipe web form
  (add/edit/delete/preview), AI-assisted bilingual import via the Claude API,
  + the device-facing bitmap API. All the "smart" logic lives here.
- `enclosure/` — 3D-printable case files for the Bambu Lab A1.

## AI-assisted recipe import

"+ הוסף מתכון" opens a paste/drag-and-drop/clipboard-image import page. Any
recipe — pasted text in any language, a dropped text file, or a dropped/pasted
photo of a recipe — is sent to the Claude API (`server/ai.py`), which returns
a structured recipe with both a Hebrew and an English version (title,
ingredients, steps). You land on the edit page afterward to review/fix the
translation before it's ever shown on the device. A "או הזינו מתכון ידנית"
link on the import page still offers the plain two-language manual form as a
fallback.

This uses your own Claude API key — set it in `server/.env` (copy
`server/.env.example`):

```
ANTHROPIC_API_KEY=sk-ant-...
```

## Database: Supabase (Postgres)

Recipes live in a free [Supabase](https://supabase.com) Postgres project
instead of a local SQLite file — `server/db.py` connects directly over the
Postgres protocol (not the Supabase client SDK/REST API), using the
connection string from **Project Settings → Database → Connection string →
Session pooler** in the Supabase dashboard (use the session pooler, not the
direct connection, if the Pi is behind ordinary IPv4 home internet — most
are). Set it in `server/.env`:

```
DATABASE_URL=postgresql://postgres.xxxxxxxx:your-password@aws-0-region.pooler.supabase.com:5432/postgres
```

Tables (`recipes`, `state`) are created automatically on first run — no
migration step needed.

## Server: local setup

```bash
cd server
python -m venv .venv
.venv\Scripts\activate      # Windows
pip install -r requirements.txt
python -m playwright install chromium
cp .env.example .env        # then edit .env: ANTHROPIC_API_KEY + DATABASE_URL
```

Test the Hebrew render pipeline standalone (writes `server/preview_test.bmp`):

```bash
python render.py
```

Run the web app + device API locally:

```bash
uvicorn app:app --reload --port 8000
```

Then open http://127.0.0.1:8000/recipes to add recipes, and
http://127.0.0.1:8000/device/next to see what the device would fetch.

## Deploying to the Raspberry Pi 5

1. Copy the `server/` folder to the Pi.
2. Repeat the setup above (`pip install -r requirements.txt`,
   `playwright install chromium` — needs the arm64 build, works fine on Pi 5).
3. Run it as a `systemd` service so it survives reboots, and make sure the Pi
   is discoverable via mDNS (avahi) as `trmnl-server.local` so the firmware
   doesn't need a hardcoded IP.

Note: the device itself only ever talks to the Pi over the LAN — it has no
idea Supabase or Claude exist. Only the Pi needs internet access, and only
for recipe reads/writes (Supabase) and AI import (Claude). See the
architecture write-up for the full picture, including how the Pi's bitmap
cache keeps the display working through a brief internet or Supabase outage.
