#!/usr/bin/env python3
"""Daily backup of the recipe book to Google Drive.

Two files a day, encrypted, in the Drive folder "רשימות גיבוי", the newest
30 days kept:
  recipes-db-YYYY-MM-DD.dump.enc   pg_dump of the recipe server's Postgres
                                   (books, cookbooks, friends, comments, prices,
                                   ratings, Hebrew translations)
  mealie-YYYY-MM-DD.zip.enc        Mealie's own backup (recipes and photos),
                                   restorable from Mealie's admin page

Runs on the Pi from cron (see README.md here). Needs only the host's python3
with requests, docker and openssl. The Mealie part runs inside the
recipe-server container so its API token never leaves it.

    backup.py            back up now
    backup.py --verify   download the newest pair and prove both restore

Config: .env next to this file (mode 600), see .env.example.
"""
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import requests

HERE = Path(__file__).resolve().parent
FOLDER = "רשימות גיבוי"   # shared with the to-do app's backup (todo-shopping-*), each prunes its own prefix
KEEP = 30
DRIVE = "https://www.googleapis.com/drive/v3/files"
UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"

# Runs inside recipe-server: Mealie makes its backup, we stream it out, then
# delete Mealie's copy so the SD card doesn't fill up.
MEALIE_BACKUP = r'''
import sys, mealie_client as m
s, base = m._session, m.MEALIE_URL + "/api/admin/backups"
before = {b["name"] for b in s.get(base, timeout=30).json()["imports"]}
s.post(base, timeout=900).raise_for_status()
new = sorted({b["name"] for b in s.get(base, timeout=30).json()["imports"]} - before)
if len(new) != 1:
    sys.exit(f"expected one new Mealie backup, got {new}")
token = s.get(f"{base}/{new[0]}", timeout=30).json()["fileToken"]
r = s.get(m.MEALIE_URL + "/api/utils/download", params={"token": token}, timeout=900)
r.raise_for_status()
s.delete(f"{base}/{new[0]}", timeout=60)
sys.stdout.buffer.write(r.content)
'''


def load_env() -> dict:
    env = {}
    for line in (HERE / ".env").read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.lstrip().startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    return env


def run(cmd: list[str], data: bytes | None = None, env: dict | None = None, timeout=900) -> bytes:
    p = subprocess.run(cmd, input=data, capture_output=True, timeout=timeout,
                       env={**os.environ, **(env or {})})
    if p.returncode != 0:
        raise RuntimeError(f"{cmd[0]} {cmd[1] if len(cmd) > 1 else ''} failed: "
                           f"{p.stderr.decode(errors='replace')[-300:]}")
    return p.stdout


OPENSSL = ["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-iter", "200000", "-salt",
           "-pass", "env:BACKUP_PASSPHRASE"]


def encrypt(data: bytes, cfg: dict) -> bytes:
    return run(OPENSSL, data, {"BACKUP_PASSPHRASE": cfg["BACKUP_PASSPHRASE"]})


def decrypt(data: bytes, cfg: dict) -> bytes:
    return run(OPENSSL[:3] + ["-d"] + OPENSSL[3:], data, {"BACKUP_PASSPHRASE": cfg["BACKUP_PASSPHRASE"]})


# ---------- Drive (drive.file scope: only the files this script made) ----------

def drive(cfg: dict) -> requests.Session:
    r = requests.post("https://oauth2.googleapis.com/token", data={
        "client_id": cfg["DRIVE_CLIENT_ID"], "client_secret": cfg["DRIVE_CLIENT_SECRET"],
        "refresh_token": cfg["DRIVE_REFRESH_TOKEN"], "grant_type": "refresh_token"}, timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"Drive sign-in failed ({r.status_code}): {r.text[:200]}. "
                           "If the token expired, run drive_token.py again.")
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
    return s


def folder(s: requests.Session) -> str:
    q = f"name = '{FOLDER}' and mimeType = 'application/vnd.google-apps.folder' and trashed = false"
    r = s.get(DRIVE, params={"q": q, "fields": "files(id)"}, timeout=30)
    r.raise_for_status()
    if found := r.json()["files"]:
        return found[0]["id"]
    r = s.post(DRIVE, json={"name": FOLDER, "mimeType": "application/vnd.google-apps.folder"}, timeout=30)
    r.raise_for_status()
    return r.json()["id"]


def upload(s: requests.Session, parent: str, name: str, data: bytes):
    # Resumable: multipart is only for files under 5 MB, and Mealie's zip is bigger.
    r = s.post(UPLOAD, params={"uploadType": "resumable"}, timeout=30,
               json={"name": name, "parents": [parent]})
    r.raise_for_status()
    r = s.put(r.headers["Location"], data=data, timeout=900,
              headers={"Content-Type": "application/octet-stream"})
    r.raise_for_status()


def listing(s: requests.Session, parent: str, prefix: str) -> list[dict]:
    """Newest first (names carry the date)."""
    r = s.get(DRIVE, timeout=30, params={
        "q": f"'{parent}' in parents and trashed = false and name contains '{prefix}'",
        "orderBy": "name desc", "fields": "files(id,name,size)", "pageSize": 200})
    r.raise_for_status()
    return [f for f in r.json()["files"] if f["name"].startswith(prefix)]


# ---------- alerts ----------

def notify(cfg: dict, ok: bool, text: str):
    """Uptime Kuma push (a missed day alerts too) and, on failure, Telegram."""
    if url := cfg.get("KUMA_PUSH_URL"):
        try:
            requests.get(url, params={"status": "up" if ok else "down", "msg": text[:200]}, timeout=20)
        except requests.RequestException:
            pass
    if not ok and cfg.get("TELEGRAM_BOT_TOKEN") and cfg.get("TELEGRAM_CHAT_ID"):
        requests.post(f"https://api.telegram.org/bot{cfg['TELEGRAM_BOT_TOKEN']}/sendMessage",
                      json={"chat_id": cfg["TELEGRAM_CHAT_ID"],
                            "text": f"⚠️ גיבוי ספר המתכונים נכשל\n{text[:3500]}"}, timeout=20)


# ---------- the two jobs ----------

def backup(cfg: dict) -> str:
    day = datetime.now().strftime("%Y-%m-%d")
    db = run(["docker", "exec", "recipe-db", "pg_dump", "-U", "recipes", "-d", "recipes", "-Fc"])
    mealie = run(["docker", "exec", "-i", "recipe-server", "python", "-"], MEALIE_BACKUP.encode())
    if len(db) < 10_000 or not mealie.startswith(b"PK"):
        raise RuntimeError(f"suspicious backup: db {len(db)} bytes, mealie starts {mealie[:4]!r}")
    s = drive(cfg)
    parent = folder(s)
    upload(s, parent, f"recipes-db-{day}.dump.enc", encrypt(db, cfg))
    upload(s, parent, f"mealie-{day}.zip.enc", encrypt(mealie, cfg))
    for prefix in ("recipes-db-", "mealie-"):
        for old in listing(s, parent, prefix)[KEEP:]:
            s.delete(f"{DRIVE}/{old['id']}", timeout=30)
    record_success()
    return f"{day}: db {len(db) // 1024} KB, mealie {len(mealie) // 1024} KB"


def verify(cfg: dict) -> str:
    """Restore test: newest pair from Drive → decrypt → pg_restore into a
    throwaway Postgres, and read Mealie's database.json from its zip."""
    import io
    import zipfile
    s = drive(cfg)
    parent = folder(s)
    got = {}
    for prefix in ("recipes-db-", "mealie-"):
        newest = listing(s, parent, prefix)[0]
        r = s.get(f"{DRIVE}/{newest['id']}", params={"alt": "media"}, timeout=900)
        r.raise_for_status()
        got[prefix] = (newest["name"], decrypt(r.content, cfg))
    with zipfile.ZipFile(io.BytesIO(got["mealie-"][1])) as z:
        data = json.loads(z.read("database.json"))
        photos = sum(1 for n in z.namelist() if "/images/" in n)
    recipes = len(data.get("recipes", []))
    name = "recipes-restore-test"
    run(["docker", "run", "-d", "--rm", "--name", name, "--memory", "300m", "--memory-swap", "300m",
         "-e", "POSTGRES_PASSWORD=t", "-e", "POSTGRES_DB=t", "postgres:16-alpine"])
    try:
        run(["sh", "-c", f"for i in $(seq 30); do docker exec {name} pg_isready -U postgres -q && exit 0; sleep 1; done; exit 1"])
        run(["docker", "exec", "-i", name, "pg_restore", "-U", "postgres", "-d", "t", "--no-owner"],
            got["recipes-db-"][1])
        owned = run(["docker", "exec", name, "psql", "-U", "postgres", "-d", "t", "-Atc",
                     "select count(*) from book_recipes"]).decode().strip()
    finally:
        subprocess.run(["docker", "stop", name], capture_output=True)
    return (f"{got['recipes-db-'][0]}: {owned} recipes owned by books restored into Postgres. "
            f"{got['mealie-'][0]}: {recipes} recipes and {photos} photo files in Mealie's backup.")


def record_success():
    """For the app's diagnostics: /health reports state.last_backup. Best effort:
    a backup that reached Drive is a success even if this write fails."""
    stamp = datetime.now().strftime("%Y-%m-%dT%H:%M")
    sql = ("INSERT INTO state (key, value) VALUES ('last_backup', %s) "
           "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value")
    try:
        run(["docker", "exec", "recipe-db", "psql", "-U", "recipes", "-d", "recipes", "-qc",
             sql.replace("%s", f"'{stamp}'")], timeout=30)
    except Exception as e:
        print(f"last_backup not recorded: {e}", file=sys.stderr)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    cfg = load_env()
    try:
        text = verify(cfg) if "--verify" in sys.argv else backup(cfg)
    except Exception as e:
        notify(cfg, False, f"{type(e).__name__}: {e}")
        print(f"FAILED: {e}", file=sys.stderr)
        sys.exit(1)
    notify(cfg, True, text)
    print(text)


if __name__ == "__main__":
    main()
