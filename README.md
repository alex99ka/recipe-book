# TRMNL Hebrew Recipe Book

Battery-powered e-ink recipe display built from a TRMNL 7.5" (OG) DIY Kit,
self-hosted on a Raspberry Pi 5 (no TRMNL cloud/subscription needed). The
original design plan is at
`C:\Users\User\.claude\plans\i-want-to-use-piped-hartmanis.md`, but the
architecture has since moved on (Supabase instead of SQLite, ESPHome instead
of custom Arduino firmware, Mealie instead of a hand-built recipe form) — the
sections below are the current source of truth.

## How it works

Recipes are managed in **[Mealie](https://mealie.io)** (self-hosted, open
source — add recipes manually, import from a URL, whatever Mealie supports).
Tag a recipe `trmnl` and it shows up on the display. A small FastAPI service
on the Pi watches for tagged recipes, translates each one to Hebrew with the
Claude API the first time it sees it (or whenever its Mealie content
changes), and serves the current one as a pre-rendered image. The device
itself — running **ESPHome**, not custom firmware — wakes on a button press,
fetches that image, draws it, and goes back to deep sleep.

## Layout

- `firmware/trmnl-recipes.yaml` — ESPHome config for the XIAO ESP32-S3 (wake
  on button, fetch + draw the current recipe, report battery, deep sleep).
  Uses ESPHome's own built-in driver for this exact panel — no custom
  display/driver code.
- `server/` — FastAPI app that runs on the Pi: syncs Hebrew translations from
  Mealie-tagged recipes (`mealie_client.py`, `ai.py`, `db.py`), renders them
  for the e-ink panel (`render.py`), and serves the device API + a small
  sync-status page (`app.py`).
- `enclosure/` — 3D-printable case files for the Bambu Lab A1.

## Recipe backend: Mealie

Recipe entry/editing happens in Mealie's own web UI — this project doesn't
duplicate that. Deploy Mealie on the Pi (or anywhere reachable from it) per
[Mealie's docs](https://docs.mealie.io) (Docker Compose is the standard
route), create a `trmnl` tag, and tag whichever recipes you want on the
display. Generate a long-lived API token in Mealie under
`/user/profile/api-tokens`.

## AI translation

`server/ai.py` sends a tagged recipe's title/ingredients/steps (whatever
language they're in) to the Claude API (`claude-opus-5`,
`client.messages.parse` against a Pydantic schema) and gets back natural,
idiomatic Hebrew — not a literal translation, and with ingredient/step counts
guaranteed to match the source. Translations are cached in Supabase keyed by
Mealie's `updatedAt`, so editing a recipe in Mealie triggers exactly one
re-translation, not one per device fetch.

## Database: Supabase (Postgres)

The Hebrew translation cache (not the recipes themselves — Mealie owns
those) lives in a free [Supabase](https://supabase.com) Postgres project.
`server/db.py` connects directly over the Postgres protocol (not the
Supabase client SDK/REST API), using the connection string from **Project
Settings → Database → Connection string → Session pooler** in the Supabase
dashboard (use the session pooler, not the direct connection, if the Pi is
behind ordinary IPv4 home internet — most are).

Set both in `server/.env` (copy `server/.env.example`):

```
ANTHROPIC_API_KEY=sk-ant-...
DATABASE_URL=postgresql://postgres.xxxxxxxx:your-password@aws-0-region.pooler.supabase.com:5432/postgres
MEALIE_URL=http://mealie.local:9000
MEALIE_API_TOKEN=your-mealie-api-token
MEALIE_DISPLAY_TAG=trmnl
```

Tables are created automatically on first run — no migration step needed.

## Server: local setup

```bash
cd server
python -m venv .venv
.venv\Scripts\activate      # Windows
pip install -r requirements.txt
python -m playwright install chromium
cp .env.example .env        # then fill in the four values above
```

Test the Hebrew render pipeline standalone (writes `server/preview_test.png`):

```bash
python render.py
```

Run the web app + device API locally:

```bash
uvicorn app:app --reload --port 8000
```

Then open http://127.0.0.1:8000/status to see which tagged Mealie recipes
are translated, and http://127.0.0.1:8000/device/next.png to see what the
device would fetch.

## Deploying to the Raspberry Pi 5

1. Copy the `server/` folder to the Pi.
2. Repeat the setup above (`pip install -r requirements.txt`,
   `playwright install chromium` — needs the arm64 build, works fine on Pi 5).
3. Run it as a `systemd` service so it survives reboots, and make sure the Pi
   is discoverable via mDNS (avahi) as `trmnl-server.local` so the device
   doesn't need a hardcoded IP.

Note: the device itself only ever talks to the Pi over the LAN — it has no
idea Supabase, Claude, or Mealie exist. Only the Pi needs internet access,
and only for Mealie/Supabase reads-writes and AI translation. See the
architecture write-up for the full picture, including how the Pi's bitmap
cache keeps the display working through a brief internet outage.

## Firmware: ESPHome

```bash
cd firmware
cp secrets.yaml.example secrets.yaml   # fill in WiFi + generate an API key:
esphome secrets generate-key            #   esphome secrets generate-key
esphome run trmnl-recipes.yaml
```

Panel driver, SPI pins, and display model in `trmnl-recipes.yaml` are
confirmed against Seeed's own ESPHome cookbook for this exact board. The
button-wake pin and battery-ADC-enable pin are best-effort — the YAML flags
exactly which two values to double-check against your board's schematic
before first flash.
