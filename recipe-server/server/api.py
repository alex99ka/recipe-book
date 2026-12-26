"""JSON API for the recipe book app: /api/v1.

This is the only part of the server reachable from the internet (through
Tailscale Funnel, which forwards /api/v1 and /device). The Jinja pages stay
LAN-only, and /device/* too, except for the panels in FUNNEL_PANELS (a
friend's panel, by its long random id); see funnel_guard below.

Every call carries `Authorization: Bearer <Firebase ID token>` from the to-do
app's Firebase project. The caller's books are their to-do households (or a
personal book); `X-Book: <book key>` picks one, defaulting to the first.
A recipe outside the caller's books is a 404, never a 403, so ids can't be probed.

Recipe content lives in Mealie; ownership, prices, ratings and the Hebrew live
in Postgres. Heavy work (translation, stock photo, auto-tagging) runs in the
background after a create, exactly as the web pages do it.
"""
import base64
import binascii
from datetime import date, datetime
import hashlib
import io
import ipaddress
import json
import os
import re
import threading
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Literal, Optional
from urllib.parse import quote, urlparse

import requests
from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from pydantic import BaseModel

import accounts
import alerts
import books
import cookbooks
import db
import mealie_client
import netguard
import pricing
import push

PREFIX = "/api/v1"
router = APIRouter(prefix=PREFIX)

MAX_CREATES_PER_MONTH = int(os.environ.get("MAX_CREATES_PER_BOOK_PER_MONTH", "100"))
CORS_ORIGINS = [o.strip() for o in os.environ.get(
    "CORS_ORIGINS",
    "https://localhost,capacitor://localhost,http://localhost:8100,"
    "https://alex-recipe-book.web.app,https://alex-recipe-book.firebaseapp.com,"
    # The to-do web app: friends (from-invite, removing a friend).
    "https://alex-todo-shopping.web.app,https://alex-todo-shopping.firebaseapp.com",
).split(",") if o.strip()]
# Both web apps' Hosting preview channels (alex-recipe-book--next-xxxx.web.app).
CORS_ORIGIN_REGEX = r"https://alex-(recipe-book|todo-shopping)--[a-z0-9-]+\.web\.app"
COVERS_DIR = Path(__file__).parent / "static" / "covers"


def _web():
    """The web app module, for the helpers it already has (translation, photo
    search, auto-tagging, parsing). Imported late: app.py imports this module."""
    import app as web
    return web


class ApiError(HTTPException):
    def __init__(self, status: int, code: str, message: str = ""):
        super().__init__(status_code=status, detail={"error": code, "message": message})


# ---------- rate limiting ----------

class RateLimiter:
    """Sliding window per (uid, bucket). In memory: one process, one Pi."""

    def __init__(self):
        self._hits: dict[tuple, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, uid: str, bucket: str, limit: int, window_s: int):
        now = time.monotonic()
        with self._lock:
            q = self._hits[(uid, bucket)]
            while q and q[0] <= now - window_s:
                q.popleft()
            if len(q) >= limit:
                raise ApiError(429, "rate_limited", "יותר מדי בקשות. נסו שוב בעוד כמה דקות.")
            q.append(now)

    def reset(self):
        with self._lock:
            self._hits.clear()


limiter = RateLimiter()
LIMITS = {
    "any": (600, 60),          # all calls: 600 a minute
    "create": (10, 3600),      # new recipes (yt-dlp, scraping, Claude): 10 an hour
    "ai": (30, 3600),          # other Claude calls (shopping list): 30 an hour
    "invite": (20, 86400),     # making or accepting friend invites: 20 a day
    "send": (30, 3600),        # sending to friends (each a Mealie copy): 30 an hour
    "comment": (120, 3600),    # comments: 120 an hour
    "report": (10, 3600),      # problem reports to Telegram: 10 an hour
}


def _limit(uid: str, bucket: str):
    limit, window = LIMITS[bucket]
    limiter.check(uid, bucket, limit, window)


# ---------- who is calling ----------

class Ctx:
    def __init__(self, user: accounts.User, books_: list[dict], book: dict):
        self.user = user
        self.books = books_
        self.book = book
        self.keys = {b["key"] for b in books_}

    @property
    def quota_key(self) -> str:
        """Whose monthly cap a new recipe counts against: in a shared book, the
        caller's own book's, or every new shared book would be a fresh cap."""
        return self.books[0]["key"] if self.book["kind"] == "shared" else self.book["key"]

    @property
    def admin(self) -> bool:
        return accounts.is_admin(self.user.uid)


def _verified(authorization: str) -> accounts.User:
    """Who is calling, before any allowlist check."""
    if not authorization.lower().startswith("bearer "):
        raise ApiError(401, "unauthenticated", "צריך להתחבר.")
    try:
        user = accounts.verify_token(authorization[7:].strip())
    except accounts.AuthError:
        raise ApiError(401, "unauthenticated", "צריך להתחבר מחדש.")
    _limit(user.uid, "any")
    return user


def current(authorization: str = Header(""), x_book: str = Header(""),
            x_lang: str = Header("")) -> Ctx:
    user = _verified(authorization)

    try:
        households = books.households(user.uid)
    except books.HouseholdsUnavailable:
        raise ApiError(503, "accounts_unavailable",
                       "לא הצלחתי לבדוק את החשבון מול Google כרגע. נסו שוב מאוחר יותר.")
    # Open to every Google account: one outside any household gets a book of
    # their own. Claude's cost is held by the monthly cap per book and the
    # rate limits, not by who may sign in.
    if books.touch_user(user, lang_of(x_lang)) and not accounts.is_admin(user.uid):
        raise ApiError(403, "blocked", "החשבון הזה נחסם. אם זו טעות, פנו למנהל.")
    all_books = books.books_for(user, households)
    book = next((b for b in all_books if b["key"] == x_book), all_books[0])
    return Ctx(user, all_books, book)


# The app's language. Hebrew is the master copy; the others are made from it.
LANGS = ("ru", "en")


def lang_of(x_lang: str = Header("")) -> str:
    return x_lang if x_lang in LANGS else "he"


_HE = re.compile("[\u0590-\u05FF]")
_CYR = re.compile("[\u0400-\u04FF]")
_LAT = re.compile("[A-Za-z]")


def _needs(lang: str, text: str) -> bool:
    """Whether [text] has words that are not in [lang]'s script."""
    he, cyr, lat = _HE.search(text), _CYR.search(text), _LAT.search(text)
    if not (he or cyr or lat):
        return False                         # numbers, emoji: nothing to translate
    return {"he": not he, "ru": not cyr, "en": bool(he or cyr)}[lang]


_terming: set[tuple[str, str]] = set()


def _terms_bg(lang: str, texts: list[str]):
    """Labels in [lang], once, 60 to a call, off the request."""
    with _bg_lock:
        texts = [x for x in texts if (lang, x) not in _terming]
        _terming.update((lang, x) for x in texts)
    if not texts:
        return

    def run():
        try:
            for i in range(0, len(texts), 60):
                chunk = texts[i:i + 60]
                out = _web().ai.translate_texts(lang, chunk)
                if len(out) == len(chunk):
                    db.put_terms(lang, dict(zip(chunk, out)))
        except Exception as e:
            alerts.failed("translation", e)
            pass                             # the next /labels asks again
        else:
            alerts.ok("translation")
        finally:
            with _bg_lock:
                _terming.difference_update((lang, x) for x in texts)

    threading.Thread(target=run, daemon=True).start()


# ---------- Mealie, scoped to books ----------

def _adopt_orphans(items: list[dict]):
    """Recipes added outside the API (the LAN web pages, Mealie itself) belong to
    the book the migration named as the home for them, so nothing goes missing
    from the app while the web pages are still in use."""
    home = db.get_state("orphan_book")
    if not home:
        return
    owned = books.owned_ids()
    for r in items:
        if r.get("id") and r["id"] not in owned:
            books.add_recipe(r["id"], r["slug"], home)


def _book_items(ctx: Ctx) -> tuple[list[dict], dict]:
    """Mealie summaries of every recipe in the current book, newest first."""
    try:
        items = mealie_client.list_all_recipes()
    except requests.RequestException:
        raise ApiError(502, "backend_unavailable", "שרת המתכונים לא זמין כרגע.")
    _adopt_orphans(items)
    mine = books.recipes_in(ctx.book["key"])
    out = []
    for r in items:
        row = mine.get(r.get("id"))
        if row is None:
            continue
        if row["slug"] != r["slug"]:          # renamed in Mealie directly
            books.set_slug(r["id"], r["slug"])
        out.append(r)
    return out, mine


def _owned(ctx: Ctx, recipe_id: str) -> dict:
    """The ownership row, if the caller may see this recipe; 404 otherwise."""
    row = books.owner_of(recipe_id)
    if not row or row["book_key"] not in ctx.keys:
        raise ApiError(404, "not_found", "המתכון לא נמצא.")
    return row


def _get(row: dict) -> dict:
    """Full Mealie recipe for an ownership row, following a rename if needed."""
    try:
        r = mealie_client.get_recipe(row["slug"])
        # A slug can be reused by a different recipe after a rename or delete
        # in Mealie; only the id says it is the same one.
        if r.get("id") == row["recipe_id"]:
            return r
    except requests.HTTPError as e:
        if e.response is None or e.response.status_code != 404:
            raise ApiError(502, "backend_unavailable", "שרת המתכונים לא זמין כרגע.")
    except requests.RequestException:
        raise ApiError(502, "backend_unavailable", "שרת המתכונים לא זמין כרגע.")
    # Not under its stored slug: renamed in Mealie, or deleted there.
    try:
        for r in mealie_client.list_all_recipes():
            if r.get("id") == row["recipe_id"]:
                books.set_slug(row["recipe_id"], r["slug"])
                return mealie_client.get_recipe(r["slug"])
    except requests.RequestException:
        raise ApiError(502, "backend_unavailable", "שרת המתכונים לא זמין כרגע.")
    books.remove_recipe(row["recipe_id"])
    raise ApiError(404, "not_found", "המתכון לא נמצא.")


# ---------- shaping ----------

HIDDEN_TAGS = set(mealie_client.OWNERS) | {mealie_client.DISPLAY_TAG}


def _image(r: dict) -> Optional[str]:
    rid, version = r.get("id"), r.get("image")
    if not rid or not version:
        return None
    v = str(version)
    return f"{PREFIX}/images/{rid}?v={quote(v)}&sig={books.image_sig(rid, v)}"


def _cover(book: dict) -> Optional[str]:
    if not book.get("cover"):
        return None
    name = Path(book["cover"]).name
    return f"{PREFIX}/covers/{name}?sig={books.image_sig('cover', name)}"


def _plain_tags(r: dict) -> tuple[Optional[str], list[str]]:
    tags = [t for t in mealie_client.names_of(r, "tags") if t not in HIDDEN_TAGS]
    return mealie_client.split_source_book(tags, cookbooks.TAGS)


def _translating(slug: str) -> bool:
    return slug in _translating_now


def _he_hash(tr: dict) -> str:
    """Which Hebrew a translation was made from: a new one means translate again."""
    return hashlib.sha256(json.dumps(
        [tr["title_he"], tr["ingredients_he"], tr["steps_he"], tr["servings"], tr["time_minutes"]],
        ensure_ascii=False).encode()).hexdigest()[:32]


def _fresh(tr: Optional[dict], lt: Optional[dict]) -> Optional[dict]:
    """[lt] when it was made from the current Hebrew [tr], else None."""
    return lt if tr and lt and lt["he_hash"] == _he_hash(tr) else None


PLAN_DAYS = 7


def _planned(row: dict) -> Optional[str]:
    """When the recipe was marked "want to make", while that is under a week old."""
    from datetime import datetime, timedelta, timezone
    at = row.get("planned_at")
    return at.isoformat() if at and at > datetime.now(timezone.utc) - timedelta(days=PLAN_DAYS) else None


def _summary(r: dict, tr: Optional[dict], rating, row: dict, lt: Optional[dict] = None,
             lang: str = "he") -> dict:
    source_book, tags = _plain_tags(r)
    lt = _fresh(tr, lt)
    return {
        "id": r["id"],
        "title": lt["title"] if lt else tr["title_he"] if tr else r.get("name", ""),
        "name": r.get("name", ""),
        "image": _image(r),
        "rating": rating,
        "tags": tags[:4],
        "categories": mealie_client.names_of(r, "recipeCategory")[:2],
        "sourceBook": source_book,
        "translated": lt is not None if lang != "he" else tr is not None,
        "addedBy": row.get("added_by_uid") or None,
        "createdAt": r.get("createdAt"),
        "plannedAt": _planned(row),
    }


# ---------- background work ----------

_translating_now: set[str] = set()
_bg_lock = threading.Lock()


def _translate_bg(slug: str, done_for: Optional[tuple[str, str]] = None):
    """Translate once, off the request. The web app's _ensure_translated is the
    single implementation; this only stops two requests doing it twice.
    done_for: (uid, recipe id) of a new recipe, told by push when it's ready."""
    with _bg_lock:
        if slug in _translating_now:
            return
        _translating_now.add(slug)

    def run():
        try:
            tr = _web()._ensure_translated(slug)
            if done_for:
                uid, rid = done_for
                lang, _ = _reader(uid)
                title = _title_in(slug, lang, tr)
                push.notify({uid}, "translated", PUSH_TEXT["ready"][lang], title,
                            {"recipe": rid, "title": title})
        except Exception as e:
            alerts.failed("translation", e)
            pass                     # retried on the next open
        else:
            alerts.ok("translation")
        finally:
            with _bg_lock:
                _translating_now.discard(slug)

    threading.Thread(target=run, daemon=True).start()


_lang_now: set[tuple[str, str]] = set()


def _lang_bg(slug: str, lang: str):
    """The whole recipe in [lang], once, off the request; the Hebrew first if
    there is none yet (it is what gets translated)."""
    with _bg_lock:
        if (slug, lang) in _lang_now:
            return
        _lang_now.add((slug, lang))

    def run():
        try:
            for _ in range(120):             # the Hebrew already under way: wait, don't pay twice
                if not _translating(slug):
                    break
                time.sleep(1)
            tr = _web()._ensure_translated(slug)
            if _fresh(tr, db.get_lang(slug, lang)) and db.get_lang(slug, lang)["ingredients"] is not None:
                return
            ingredients = [x for x in (tr["ingredients_he"] or "").splitlines() if x.strip()]
            steps = [x for x in (tr["steps_he"] or "").splitlines() if x.strip()]
            out = _web().ai.translate_recipe(lang, tr["title_he"], ingredients, steps,
                                             tr["servings"] or "", tr["time_minutes"] or "")
            if len(out.ingredients) != len(ingredients):
                return               # prices go by line; a mismatched list would misprice
            db.upsert_lang(slug, lang, out.title, _he_hash(tr), "\n".join(out.ingredients),
                           "\n".join(out.steps), out.servings, out.time)
        except Exception as e:
            alerts.failed("translation", e)
            pass                     # retried on the next open
        else:
            alerts.ok("translation")
        finally:
            with _bg_lock:
                _lang_now.discard((slug, lang))

    threading.Thread(target=run, daemon=True).start()


_titling: set[tuple[str, str]] = set()


def _titles_bg(lang: str, todo: list[dict]):
    """Names for a list in [lang], 50 to a call; [todo] are Hebrew rows."""
    with _bg_lock:
        todo = [tr for tr in todo if (tr["mealie_slug"], lang) not in _titling]
        _titling.update((tr["mealie_slug"], lang) for tr in todo)
    if not todo:
        return

    def run():
        try:
            for i in range(0, len(todo), 50):
                chunk = todo[i:i + 50]
                titles = _web().ai.translate_titles(lang, [tr["title_he"] for tr in chunk])
                if len(titles) != len(chunk):
                    continue
                for tr, title in zip(chunk, titles):
                    db.upsert_lang(tr["mealie_slug"], lang, title, _he_hash(tr))
        except Exception as e:
            alerts.failed("translation", e)
            pass                     # the next list asks again
        else:
            alerts.ok("translation")
        finally:
            with _bg_lock:
                _titling.difference_update((tr["mealie_slug"], lang) for tr in todo)

    threading.Thread(target=run, daemon=True).start()


# What a push says, by the reader's language.
PUSH_TEXT = {
    "ready": {"he": "המתכון מוכן", "ru": "Рецепт готов", "en": "The recipe is ready"},
    "recipe": {"he": "מתכון מ{0}", "ru": "Рецепт от {0}", "en": "A recipe from {0}"},
    "book": {"he": "ספר מתכונים מ{0}", "ru": "Книга рецептов от {0}", "en": "A recipe book from {0}"},
    "comment": {"he": "{0} על {1}", "ru": "{0} о «{1}»", "en": "{0} on {1}"},
    "the_recipe": {"he": "המתכון", "ru": "рецепт", "en": "the recipe"},
}


def _reader(uid: str) -> tuple[str, dict]:
    """A push reader's language and their aliases."""
    u = books.user(uid) or {}
    lang = u.get("lang") or "he"
    return (lang if lang in LANGS else "he"), books.aliases_of(uid)


def _title_in(slug: str, lang: str, tr: Optional[dict] = None) -> str:
    """A recipe's name in [lang] when it is translated already, else its Hebrew."""
    tr = tr or db.get_translation(slug)
    if not tr:
        return ""
    lt = _fresh(tr, db.get_lang(slug, lang)) if lang != "he" else None
    return lt["title"] if lt else tr["title_he"]


def _term(lang: str, text: str) -> str:
    return db.get_terms(lang, [text]).get(text, text) if _needs(lang, text) else text


def _after_create(slug: str, with_photo: bool, done_for: Optional[tuple[str, str]] = None):
    web = _web()
    if not with_photo:
        threading.Thread(target=web._ensure_photo, args=(slug,), daemon=True).start()
    threading.Thread(target=web._autotag, args=(slug, ""), daemon=True).start()
    _translate_bg(slug, done_for)


# ---------- routes: account ----------

@router.get("/me")
def me(ctx: Ctx = Depends(current)):
    return {
        "uid": ctx.user.uid, "email": ctx.user.email, "name": ctx.user.name,
        # The name friends see; '' = the Google name above.
        "displayName": (books.user(ctx.user.uid) or {}).get("display_name") or "",
        # 0-18, or None for the default the apps work out from the uid.
        "avatar": (books.user(ctx.user.uid) or {}).get("avatar"),
        "admin": ctx.admin,
        "books": ctx.books, "book": ctx.book["key"],
        "createsThisMonth": books.creates_this_month(ctx.quota_key),
        "createsPerMonth": None if ctx.admin else MAX_CREATES_PER_MONTH,
        "inbox": len(books.inbox_for(ctx.user.uid)),
        # This book owns the TRMNL panel, so its calendars can be managed here.
        "panel": book_panel(ctx.book["key"]) is not None,
        # Gets the Flutter app's prereleases first (patient zero).
        "early": (ctx.user.email or "").lower() in _env_list("APP_EARLY_USERS"),
    }


class PushToken(BaseModel):
    token: str


class MePatch(BaseModel):
    displayName: Optional[str] = None
    avatar: Optional[int] = None             # 0-18; -1 goes back to the default


AVATARS = 19                         # twelve foods, then pictures Alex supplied (the apps ship them)


@router.patch("/me")
def update_me(body: MePatch, ctx: Ctx = Depends(current)):
    """The name friends see; '' goes back to the Google name."""
    if body.displayName is not None:
        books.set_display_name(ctx.user.uid, " ".join(body.displayName.split())[:40])
    if body.avatar is not None:
        if not -1 <= body.avatar < AVATARS:
            raise ApiError(422, "bad_avatar", "הדמות לא קיימת.")
        books.set_avatar(ctx.user.uid, None if body.avatar < 0 else body.avatar)
    return me(ctx)


@router.put("/me/push", status_code=204)
def register_push(body: PushToken, ctx: Ctx = Depends(current)):
    """This device's FCM token, so pushes reach it."""
    if not 20 <= len(body.token) <= 4096:
        raise ApiError(422, "bad_token", "מזהה ההתראות לא תקין.")
    push.register(ctx.user.uid, body.token)
    return Response(status_code=204)


@router.post("/me/push/forget", status_code=204)
def forget_push(body: PushToken, ctx: Ctx = Depends(current)):
    """Signing out: this device stops getting this account's pushes."""
    push.forget(ctx.user.uid, body.token)
    return Response(status_code=204)


@router.get("/me/notify")
def get_notify(ctx: Ctx = Depends(current)):
    return push.prefs(ctx.user.uid)


@router.patch("/me/notify")
def set_notify(body: dict[str, bool], ctx: Ctx = Depends(current)):
    if not set(body) <= set(push.TYPES):
        raise ApiError(422, "bad_type", "סוג התראה לא מוכר.")
    push.set_prefs(ctx.user.uid, body)
    return push.prefs(ctx.user.uid)


def _env_list(name: str) -> set[str]:
    return {x.strip().lower() for x in os.environ.get(name, "").split(",") if x.strip()}


@router.get("/app-config")
def app_config():
    """Public, before sign-in: below minVersion the Flutter app shows only
    "צריך לעדכן" and stops calling. Set in the server's .env (APP_MIN_VERSION,
    APP_MIN_MESSAGE), then recreate the container."""
    return {"minVersion": os.environ.get("APP_MIN_VERSION", "0.0.0"),
            "message": os.environ.get("APP_MIN_MESSAGE", "")}


# Apps that may ask for their releases here: name -> GitHub repo.
RELEASE_REPOS = {"recipe-book": "alex99ka/recipe-book", "todo-shopping": "alex99ka/todo-shopping"}
RELEASES_TTL = 600                     # seconds between GitHub calls per app
_releases: dict[str, tuple[float, list]] = {}
_releases_lock = threading.Lock()


@router.get("/releases/{app_name}")
def releases(app_name: str):
    """Public: GitHub's newest 10 releases of one app, as GitHub sends them.

    The apps used to ask GitHub themselves, and GitHub allows 60 unsigned
    calls an hour per internet address: every phone, tablet and PC at home
    shared that, and the update check failed (U1) once it ran out. Here
    GitHub is asked at most every 10 minutes per app, with GITHUB_TOKEN from
    .env when set (5000 an hour), and the last good list is served while
    GitHub refuses."""
    repo = RELEASE_REPOS.get(app_name)
    if repo is None:
        raise ApiError(404, "not_found", "אין אפליקציה כזו.")
    with _releases_lock:
        at, cached = _releases.get(app_name, (0.0, None))
        if time.time() - at < RELEASES_TTL:
            if cached is None:
                raise ApiError(502, "backend_unavailable", "לא הצלחתי לבדוק עדכונים ב-GitHub.")
            return cached
        headers = {"Accept": "application/vnd.github+json"}
        if os.environ.get("GITHUB_TOKEN"):
            headers["Authorization"] = f"Bearer {os.environ['GITHUB_TOKEN']}"
        try:
            r = requests.get(f"https://api.github.com/repos/{repo}/releases?per_page=10",
                             headers=headers, timeout=15)
            r.raise_for_status()
            _releases[app_name] = (time.time(), r.json())
            # Kept across restarts: a restart with GitHub refusing would otherwise have nothing.
            db.set_state(f"releases:{app_name}", json.dumps(r.json()))
        except (requests.RequestException, ValueError):
            if cached is None:
                saved = db.get_state(f"releases:{app_name}")
                cached = json.loads(saved) if saved else None
            if cached is None:
                # Not again for a minute: calls while GitHub refuses still count against the limit.
                _releases[app_name] = (time.time() - RELEASES_TTL + 60, None)
                raise ApiError(502, "backend_unavailable", "לא הצלחתי לבדוק עדכונים ב-GitHub.")
            _releases[app_name] = (time.time(), cached)   # stale, and don't retry every call
        return _releases[app_name][1]


class Report(BaseModel):
    text: str
    email: Optional[str] = None
    version: str = ""
    platform: str = ""
    errors: list[str] = []
    diagnostics: list[str] = []
    # Optional screenshot, base64 (JSON keeps the endpoint one shape).
    screenshot: Optional[str] = None


MAX_SCREENSHOT = 6 * 1024 * 1024  # bytes after decoding


@router.post("/report", status_code=204)
def report(body: Report, authorization: str = Header("")):
    """Settings › "דיווח על בעיה", to Alex's Telegram. Any signed-in account
    may report (also one the allowlist turned away). The bot token stays here."""
    user = _verified(authorization)
    _limit(user.uid, "report")
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not (token and chat):
        raise ApiError(503, "report_unavailable", "הדיווח לא מוגדר בשרת.")
    text = (f"🐞 ספר מתכונים · {user.email} · {body.version} {body.platform}\n{body.text}\n\n"
            + "\n".join(body.diagnostics)
            + ("\n\nשגיאות:\n" + "\n".join(body.errors) if body.errors else ""))
    shot = None
    if body.screenshot:
        try:
            shot = base64.b64decode(body.screenshot, validate=True)
        except (binascii.Error, ValueError):
            raise ApiError(422, "bad_screenshot", "צילום המסך לא נקרא. נסו לשלוח בלעדיו.")
        if len(shot) > MAX_SCREENSHOT:
            raise ApiError(413, "too_large", "צילום המסך גדול מדי (עד 6MB).")
    try:
        r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                          json={"chat_id": chat, "text": text[:4000]}, timeout=20)
        r.raise_for_status()
        if shot:
            # After the text, so the report reads first and the picture belongs to it.
            r = requests.post(f"https://api.telegram.org/bot{token}/sendPhoto",
                              data={"chat_id": chat, "caption": f"צילום מסך · {user.email}"},
                              files={"photo": ("screenshot.jpg", shot)}, timeout=30)
            r.raise_for_status()
    except requests.RequestException:
        raise ApiError(502, "report_failed", "הדיווח לא נשלח. נסו שוב מאוחר יותר.")


# ---------- routes: admin ----------

def _admin(ctx: Ctx = Depends(current)) -> Ctx:
    if not ctx.admin:
        raise ApiError(404, "not_found", "")
    return ctx


@router.get("/admin/users")
def admin_users(ctx: Ctx = Depends(_admin)):
    return [{"uid": u["uid"], "email": u["email"], "name": u["name"], "blocked": u["blocked"],
             "admin": accounts.is_admin(u["uid"]), "books": u["books"],
             "firstSeen": u["first_seen"].isoformat(), "lastSeen": u["last_seen"].isoformat()}
            for u in books.all_users()]


class Blocked(BaseModel):
    blocked: bool


@router.put("/admin/users/{uid}/blocked", status_code=204)
def block_user(uid: str, body: Blocked, ctx: Ctx = Depends(_admin)):
    if accounts.is_admin(uid):
        raise ApiError(422, "admin", "אי אפשר לחסום מנהל.")
    if not books.set_blocked(uid, body.blocked):
        raise ApiError(404, "not_found", "החשבון לא נמצא.")
    return Response(status_code=204)


# ---------- routes: pop-ups (both apps, at open) ----------

POPUP_APPS = ("recipe", "todo")
MAX_POPUP_TITLE, MAX_POPUP_BODY = 100, 2000


class PopupBody(BaseModel):
    title: str = ""
    body: str
    apps: list[str]
    start: date
    end: date


def _popup_view(r: dict) -> dict:
    return {"image": f"{PREFIX}/popups/{r['id']}/image?v={r['image_v']}" if r["image_v"] else None,
            "id": r["id"], "title": r["title"], "body": r["body"], "apps": list(r["apps"]),
            "start": r["start_day"].isoformat(), "end": r["end_day"].isoformat()}


def _popup_row(body: PopupBody) -> tuple:
    title, text = body.title.strip(), body.body.strip()
    apps = sorted(set(body.apps))
    if not text:
        raise ApiError(422, "empty", "כתבו את הטקסט של ההודעה.")
    if len(title) > MAX_POPUP_TITLE or len(text) > MAX_POPUP_BODY:
        raise ApiError(422, "too_long", f"כותרת עד {MAX_POPUP_TITLE} תווים, טקסט עד {MAX_POPUP_BODY}.")
    if not apps or any(a not in POPUP_APPS for a in apps):
        raise ApiError(422, "bad_apps", "בחרו לפחות אפליקציה אחת.")
    if body.end < body.start:
        raise ApiError(422, "bad_dates", "תאריך הסיום לפני תאריך ההתחלה.")
    return title, text, apps, body.start, body.end


_POPUP_COLS = "id, title, body, apps, start_day, end_day, left(md5(image), 8) AS image_v"


@router.get("/popups")
def popups(app: str = ""):
    """Public, before sign-in too (a shutdown notice must reach everyone): the
    pop-ups active today for one app, oldest start first."""
    if app not in POPUP_APPS:
        raise ApiError(422, "bad_app", "app=recipe או app=todo.")
    with db.get_conn() as conn:
        rows = conn.execute(
            f"SELECT {_POPUP_COLS} FROM popups WHERE %s = ANY(apps) "
            "AND (now() AT TIME ZONE 'Asia/Jerusalem')::date BETWEEN start_day AND end_day "
            "ORDER BY start_day, id", (app,)).fetchall()
    return [_popup_view(r) for r in rows]


@router.get("/popups/{popup_id}/image")
def popup_image(popup_id: int):
    """Public, like the pop-up itself."""
    with db.get_conn() as conn:
        r = conn.execute("SELECT image FROM popups WHERE id = %s", (popup_id,)).fetchone()
    if not r or r["image"] is None:
        return Response(status_code=404)
    data = bytes(r["image"])
    return Response(content=data, media_type="image/gif" if data[:3] == b"GIF" else "image/webp",
                    headers={"Cache-Control": "public, max-age=31536000, immutable"})


@router.get("/admin/popups")
def all_popups(ctx: Ctx = Depends(_admin)):
    """Every pop-up, past and future too, newest start first."""
    with db.get_conn() as conn:
        rows = conn.execute(f"SELECT {_POPUP_COLS} FROM popups ORDER BY start_day DESC, id DESC").fetchall()
    return [_popup_view(r) for r in rows]


@router.post("/popups", status_code=201)
def add_popup(body: PopupBody, ctx: Ctx = Depends(_admin)):
    with db.get_conn() as conn:
        r = conn.execute(
            f"INSERT INTO popups (title, body, apps, start_day, end_day) VALUES (%s, %s, %s, %s, %s) "
            f"RETURNING {_POPUP_COLS}", _popup_row(body)).fetchone()
    return _popup_view(r)


@router.patch("/popups/{popup_id}")
def edit_popup(popup_id: int, body: PopupBody, ctx: Ctx = Depends(_admin)):
    with db.get_conn() as conn:
        r = conn.execute(
            "UPDATE popups SET title = %s, body = %s, apps = %s, start_day = %s, end_day = %s "
            f"WHERE id = %s RETURNING {_POPUP_COLS}", (*_popup_row(body), popup_id)).fetchone()
    if not r:
        raise ApiError(404, "not_found", "ההודעה לא נמצאה.")
    return _popup_view(r)


@router.delete("/popups/{popup_id}")
def delete_popup(popup_id: int, ctx: Ctx = Depends(_admin)):
    with db.get_conn() as conn:
        if not conn.execute("SELECT 1 FROM popups WHERE id = %s", (popup_id,)).fetchone():
            raise ApiError(404, "not_found", "ההודעה לא נמצאה.")
    return {"undo": books.to_trash(ctx.user.uid, "", [("popups", "id = %s", (popup_id,))])}


# ---------- routes: undo ----------
# A delete or a replacement answers {"undo": id}; POST /undo/{id} puts back what
# was there, once, within books.TRASH_DAYS. Everything else the apps undo by
# sending the old value again.

@router.post("/undo/{trash_id}", status_code=204)
def undo(trash_id: int, ctx: Ctx = Depends(current)):
    t = books.trashed(trash_id)
    if not t or t["uid"] != ctx.user.uid or (t["book_key"] and t["book_key"] not in ctx.keys):
        raise ApiError(404, "not_found", "כבר אי אפשר לבטל את זה.")
    data = t["data"]
    if t["kind"] == "rows":
        if any(table == "popups" for table, _ in data) and not ctx.admin:
            raise ApiError(404, "not_found", "כבר אי אפשר לבטל את זה.")
        if not books.restore_rows(trash_id):
            raise ApiError(409, "gone", "אי אפשר לבטל: מה שזה היה שייך אליו כבר נמחק.")
        return Response(status_code=204)
    if t["kind"] == "cover":
        books.restore_cover(data)
    elif t["kind"] == "prices":
        db.set_prices(data["recipe_id"], data["lines"])
    elif t["kind"] == "photo":
        r = _get(_owned(ctx, data["recipe_id"]))
        try:
            if data["photo"]:
                mealie_client.set_recipe_image(r["slug"], base64.b64decode(data["photo"]), "photo.webp")
            else:
                mealie_client.delete_recipe_image(r["slug"])
        except requests.RequestException:
            raise ApiError(502, "backend_unavailable", "שגיאה בהחזרת התמונה.")
    elif t["kind"] in ("calendar", "quote"):
        if book_panel(t["book_key"]) != data["panel"]:
            raise ApiError(409, "gone", "אי אפשר לבטל: המסך כבר לא מחובר לספר הזה.")
        with db.on_panel(data["panel"]):
            web = _web()
            load, save = ((web._calendars, web._save_calendars) if t["kind"] == "calendar"
                          else (web._quotes, web._save_quotes))
            items, key = load(), lambda x: x["url"] if t["kind"] == "calendar" else x
            if key(data["item"]) not in map(key, items):       # added again since
                items.insert(data["index"], data["item"])
                save(items)
    books.drop_trash(trash_id)
    return Response(status_code=204)


def purge_trash():
    """Undo has run out: gone for good, recipes from Mealie too."""
    while True:
        with db.get_conn() as conn:
            # Locked, so an undo at this very moment waits and then finds nothing.
            t = conn.execute("SELECT * FROM trash WHERE deleted_at < now() - make_interval(days => %s) "
                             "ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED", (books.TRASH_DAYS,)).fetchone()
            if not t:
                return
            for table, row in t["data"] if t["recipe_ids"] else []:
                if table != "book_recipes":
                    continue
                r = next((x for x in mealie_client.list_all_recipes() if x["id"] == row["recipe_id"]), None)
                if r:                                # a failure here keeps the row for tomorrow
                    mealie_client.delete_recipe(r["slug"])
                    _web()._clear_cache(r["slug"])
                    db.delete_translation(r["slug"])
            conn.execute("DELETE FROM trash WHERE id = %s", (t["id"],))


def _purge_daily():
    while True:
        try:
            purge_trash()
            alerts.ok("trash")
        except Exception as e:
            alerts.failed("trash", e)
        time.sleep(24 * 3600)


# ---------- routes: browsing ----------

@router.get("/cookbooks")
def list_cookbooks(ctx: Ctx = Depends(current)):
    items, _ = _book_items(ctx)
    counts: dict[str, int] = defaultdict(int)
    for r in items:
        source_book, _ = _plain_tags(r)
        counts[source_book] += 1
    out = []
    for b in cookbooks.COOKBOOKS:
        n = counts.get(b["tag"], 0)          # tag None = the "from the internet" bucket
        if n:
            out.append({"slug": b["slug"], "title": b["title"], "cover": _cover(b), "count": n})
    return out


def _parse_stars(value: Optional[str]):
    if value in (None, ""):
        return None
    try:
        x = float(value)
    except ValueError:
        raise ApiError(422, "bad_stars", "דירוג לא תקין.")
    if not (0.5 <= x <= 5 and x * 2 == int(x * 2)):
        raise ApiError(422, "bad_stars", "דירוג לא תקין.")
    return x


@router.get("/recipes")
def list_recipes(q: str = "", cookbook: str = "", tag: str = "", minStars: str = "",
                 collection: str = "", ctx: Ctx = Depends(current), lang: str = Depends(lang_of)):
    members = None
    if collection:
        if not collection.isdigit():
            raise ApiError(404, "not_found", "ספר המתכונים לא נמצא.")
        members = books.collection_recipe_ids(_collection(ctx, int(collection))["id"])
    items, mine = _book_items(ctx)
    if members is not None:                  # a cookbook of the book's own reads in the order added
        order = {rid: i for i, rid in enumerate(members)}
        items = sorted((r for r in items if r["id"] in order), key=lambda r: order[r["id"]])
    translations = {t["mealie_slug"]: t for t in db.list_translations()}
    langs = db.list_lang(lang) if lang != "he" else {}
    untitled = []
    ratings = db.get_ratings()
    min_stars = _parse_stars(minStars)
    book = cookbooks.BY_SLUG.get(cookbook) if cookbook else None
    if cookbook and not book:
        raise ApiError(404, "not_found", "ספר המתכונים לא נמצא.")
    needle = q.strip().lower()
    out = []
    for r in items:
        tr = translations.get(r["slug"])
        lt = _fresh(tr, langs.get(r["slug"]))
        source_book, tags = _plain_tags(r)
        cats = mealie_client.names_of(r, "recipeCategory")
        if book is not None and source_book != book["tag"]:
            continue
        if tag and tag not in tags and tag not in cats and tag != source_book:
            continue
        if min_stars and (ratings.get(r["id"]) or 0) < min_stars:
            continue
        if needle:
            hay = " ".join([r.get("name", ""), tr["title_he"] if tr else "",
                            lt["title"] if lt else ""] + tags + cats).lower()
            if needle not in hay:
                continue
        if lang != "he" and tr and not lt:
            untitled.append(tr)
        out.append(_summary(r, tr, ratings.get(r["id"]), mine[r["id"]], lt, lang))
    if untitled:
        _titles_bg(lang, untitled)
    if book is not None:                     # a cookbook reads in its own page order
        out.sort(key=lambda s: s["createdAt"] or "")
    return out


@router.get("/labels")
def labels(ctx: Ctx = Depends(current), lang: str = Depends(lang_of)):
    """{text: in the caller's language} for every tag, category, cookbook, book
    and inbox title they can see; the app shows these, and keeps sending the
    originals. What is not translated yet is started in the background and
    left out (the app shows the original meanwhile)."""
    items, _ = _book_items(ctx)
    texts: set[str] = set()
    for r in items:
        source_book, tags = _plain_tags(r)
        texts.update(tags)
        texts.update(mealie_client.names_of(r, "recipeCategory"))
        if source_book:
            texts.add(source_book)
    texts.update(c["title"] for c in books.collections_in(ctx.book["key"]))
    texts.update(b["title"] for b in cookbooks.COOKBOOKS)
    texts.update(b["title"] for b in ctx.books)
    texts.update(i["title"] for i in books.inbox_for(ctx.user.uid))
    need = sorted(x for x in texts if x and _needs(lang, x))
    have = db.get_terms(lang, need)
    missing = [x for x in need if x not in have]
    if missing:
        _terms_bg(lang, missing)
    return have


class TextsBody(BaseModel):
    texts: list[str]


@router.post("/translate")
def translate(body: TextsBody, ctx: Ctx = Depends(current), lang: str = Depends(lang_of)):
    """Longer app text (what's new in a version) in the caller's language,
    translated once and kept; {text: translation}."""
    texts = [x[:4000] for x in body.texts[:10] if x.strip()]
    need = [x for x in texts if _needs(lang, x)]
    have = db.get_terms(lang, need)
    missing = [x for x in need if x not in have]
    if missing:
        _limit(ctx.user.uid, "ai")
        try:
            out = _web().ai.translate_texts(lang, missing)
        except Exception:
            raise ApiError(502, "ai_failed", "התרגום נכשל.")
        if len(out) == len(missing):
            db.put_terms(lang, dict(zip(missing, out)))
            have.update(zip(missing, out))
    return {x: have.get(x, x) for x in texts}


@router.get("/tags")
def list_tags(ctx: Ctx = Depends(current)):
    """Tags and categories used in this book (Mealie's lists span every book)."""
    items, _ = _book_items(ctx)
    tags, cats = set(), set()
    for r in items:
        _, t = _plain_tags(r)
        tags.update(t)
        cats.update(mealie_client.names_of(r, "recipeCategory"))
    return {"tags": sorted(tags), "categories": sorted(cats)}


def _detail(r: dict, row: dict, lang: str = "he") -> dict:
    tr = db.get_translation(r["slug"])
    web = _web()
    ingredients = web._shown_ingredients(r, tr)
    lt = _fresh(tr, db.get_lang(r["slug"], lang)) if lang != "he" else None
    if lt and lt["ingredients"] is None:
        lt = None                            # only its title so far
    if lt:
        steps = [x for x in (lt["steps"] or "").splitlines() if x.strip()]
        servings, total_time = lt["servings"] or tr["servings"], lt["time_text"] or tr["time_minutes"]
    elif tr:
        steps = [x for x in (tr["steps_he"] or "").splitlines() if x.strip()]
        servings, total_time = tr["servings"], tr["time_minutes"]
    else:
        steps = mealie_client.instruction_lines(r)
        servings = str(r.get("recipeServings") or "")
        total_time = str(r.get("totalTime") or "")
    prices = pricing.match(ingredients, db.get_prices(r["id"]))
    if lt:
        # Prices stay keyed to the Hebrew lines; only the words shown change.
        shown = [x for x in lt["ingredients"].splitlines() if x.strip()]
        if len(shown) == len(prices):
            prices = [{**p, "line": line} for p, line in zip(prices, shown)]
            ingredients = shown
    source_book, tags = _plain_tags(r)
    return {
        **_summary(r, tr, db.get_ratings().get(r["id"]), row, lt, lang),
        "ingredients": ingredients,
        "steps": steps,
        "servings": servings,
        "totalTime": total_time,
        "tags": tags,
        "categories": mealie_client.names_of(r, "recipeCategory"),
        "sourceUrl": r.get("orgURL") or "",
        # what the edit screen changes: the lines as stored, not their translation
        "sourceIngredients": mealie_client.ingredient_lines(r),
        "sourceSteps": mealie_client.instruction_lines(r),
        "prices": prices,
        "cost": pricing.summary(prices, servings),
        "nutrition": mealie_client.nutrition_of(r),   # per serving; None until estimated
        "translating": (not tr and _translating(r["slug"])) or (r["slug"], lang) in _lang_now,
        "copiedFrom": row.get("copied_from"),
        "book": row["book_key"],
        "collections": books.collections_of(row["recipe_id"]),
    }


@router.get("/recipes/{recipe_id}")
def get_recipe(recipe_id: str, ctx: Ctx = Depends(current), lang: str = Depends(lang_of)):
    row = _owned(ctx, recipe_id)
    r = _get(row)
    if lang != "he":
        d = _detail(r, books.owner_of(recipe_id), lang)
        if not d["translated"]:
            _lang_bg(r["slug"], lang)            # the Hebrew too, if that is missing
            d["translating"] = True
        return d
    if db.get_translation(r["slug"]) is None:
        _translate_bg(r["slug"])
    return _detail(r, books.owner_of(recipe_id))


# ---------- routes: creating ----------

class NewRecipe(BaseModel):
    url: str = ""
    text: str = ""
    collections: list[int] = []          # the book's own cookbooks to put it in


def _check_quota(ctx: Ctx):
    _limit(ctx.user.uid, "create")
    if not ctx.admin and books.creates_this_month(ctx.quota_key) >= MAX_CREATES_PER_MONTH:
        raise ApiError(429, "monthly_cap",
                       f"הגעתם למכסה של {MAX_CREATES_PER_MONTH} מתכונים חדשים החודש.")


def _created(ctx: Ctx, slug: str, with_photo: bool = False,
             collection_ids: tuple[int, ...] = ()) -> JSONResponse:
    r = mealie_client.get_recipe(slug)
    books.add_recipe(r["id"], r["slug"], ctx.book["key"], ctx.user.uid)
    books.count_create(ctx.quota_key)
    for cid in collection_ids:
        books.add_to_collection(cid, r["id"])
    _after_create(r["slug"], with_photo, (ctx.user.uid, r["id"]))
    return JSONResponse({"id": r["id"], "translating": True}, status_code=202)


def _from_url(url: str) -> Optional[str]:
    import video
    from playwright.sync_api import Error as PlaywrightError
    web = _web()
    try:
        if video.is_video_url(url):
            raw, meta = video.gather_text(url)
            if len(raw) < video.MIN_USEFUL_CHARS:
                raise ApiError(422, "video_no_text",
                               "לא הצלחתי לחלץ מספיק טקסט מהסרטון. נסו להדביק את תיאור הסרטון.")
            slug = web._create_from_text(raw)
            if slug:
                try:
                    mealie_client.set_source_url(slug, meta["url"])
                except requests.RequestException:
                    pass
                # Before the background stock-photo search, which then skips it.
                video.attach_thumbnail(slug, meta)
            return slug
        try:
            return mealie_client.create_from_url(url)
        except requests.RequestException:
            # Mealie's scraper needs recipe metadata; otherwise read the page in
            # a real browser and let Claude find the recipe, as the web form does.
            return web._create_from_text(web.render.fetch_page_text(url))
    except PlaywrightError:
        raise ApiError(422, "url_unreachable", "לא הצלחתי לפתוח את הקישור.")
    except RuntimeError:
        raise ApiError(422, "video_no_text",
                       "לא הצלחתי לחלץ מספיק טקסט מהסרטון. נסו להדביק את תיאור הסרטון.")


@router.post("/recipes")
def create_recipe(body: NewRecipe, ctx: Ctx = Depends(current)):
    """From a link (web page or cooking video) or pasted text. 202: the recipe
    exists; its Hebrew, photo and tags follow in the background."""
    url, text = body.url.strip(), body.text.strip()
    if url and not url.startswith(("http://", "https://")):
        raise ApiError(422, "bad_url", "הקישור צריך להתחיל ב-http.")
    if url and not netguard.public_url(url):
        raise ApiError(422, "bad_url", "אפשר לייבא רק מקישור לאתר ציבורי.")
    if not url and not text:
        raise ApiError(422, "empty", "הדביקו קישור או טקסט של מתכון.")
    # Checked before anything is created or counted against the monthly cap.
    cids = tuple(_collection(ctx, cid)["id"] for cid in dict.fromkeys(body.collections))
    _check_quota(ctx)
    try:
        slug = _from_url(url) if url else _web()._create_from_text(text)
    except requests.RequestException:
        raise ApiError(502, "backend_unavailable", "שגיאה בשמירת המתכון.")
    if not slug:
        raise ApiError(422, "no_recipe", "לא זיהיתי מתכון.")
    return _created(ctx, slug, collection_ids=cids)


MAX_UPLOAD = 15 * 1024 * 1024


async def _read_upload(f: Optional[UploadFile]) -> Optional[bytes]:
    if f is None or not f.filename:
        return None
    data = await f.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise ApiError(413, "too_large", "הקובץ גדול מדי (עד 15MB).")
    return data


@router.post("/recipes/upload")
async def create_from_file(source: UploadFile = File(...), photo: Optional[UploadFile] = File(None),
                           collections: str = Form(""), ctx: Ctx = Depends(current)):
    """From a photo of a recipe (printed or handwritten) or a PDF. `photo` is an
    optional picture of the dish to attach; `collections` is comma-separated
    ids of the book's own cookbooks to put it in."""
    raw_ids = [x.strip() for x in collections.split(",") if x.strip()]
    if not all(x.isdigit() for x in raw_ids):
        raise ApiError(404, "not_found", "ספר המתכונים לא נמצא.")
    cids = tuple(_collection(ctx, int(x))["id"] for x in dict.fromkeys(raw_ids))
    data = await _read_upload(source)
    if not data:
        raise ApiError(422, "empty", "לא נבחר קובץ.")
    dish = await _read_upload(photo)
    ctype = source.content_type or ""
    is_pdf = ctype == "application/pdf" or source.filename.lower().endswith(".pdf")
    if not is_pdf and not ctype.startswith("image/"):
        raise ApiError(415, "bad_type", "אפשר להעלות תמונה או PDF.")
    _check_quota(ctx)

    def work():                      # Claude and Mealie calls block: keep them off the event loop
        web = _web()
        try:
            slug = (web._create_from_text(web._pdf_text(data)) if is_pdf
                    else web._create_from_image(data, ctype))
            if slug and dish:
                mealie_client.set_recipe_image(slug, dish, photo.filename)
        except requests.RequestException:
            raise ApiError(502, "backend_unavailable", "שגיאה בשמירת המתכון.")
        if not slug:
            raise ApiError(422, "no_recipe", "לא זיהיתי מתכון.")
        return _created(ctx, slug, with_photo=bool(dish), collection_ids=cids)

    return await run_in_threadpool(work)


# ---------- routes: changing ----------

class RecipePatch(BaseModel):
    name: Optional[str] = None
    tags: Optional[list[str]] = None
    categories: Optional[list[str]] = None
    sourceUrl: Optional[str] = None
    ingredients: Optional[list[str]] = None   # in the source language, one line each
    steps: Optional[list[str]] = None


@router.patch("/recipes/{recipe_id}")
def update_recipe(recipe_id: str, body: RecipePatch, ctx: Ctx = Depends(current),
                  lang: str = Depends(lang_of)):
    row = _owned(ctx, recipe_id)
    r = _get(row)
    slug = r["slug"]
    web = _web()
    try:
        if body.name is not None and body.name.strip() and body.name.strip() != r.get("name"):
            new_slug = mealie_client.rename_recipe(slug, body.name.strip()) or slug
            if new_slug != slug:
                books.set_slug(recipe_id, new_slug)
                web._clear_cache(slug)
                db.delete_translation(slug)   # re-made for the new name on next open
                slug = new_slug
        if body.tags is not None or body.categories is not None:
            current_tags = mealie_client.names_of(r, "tags")
            # Hidden tags (owner, display) are kept, never set from the app.
            kept = [t for t in current_tags if t in HIDDEN_TAGS]
            source_book, plain = _plain_tags(r)
            tags = body.tags if body.tags is not None else plain
            tags = [t.strip() for t in tags if t.strip() and t.strip() not in HIDDEN_TAGS]
            if source_book and source_book not in tags:
                tags.append(source_book)
            cats = (body.categories if body.categories is not None
                    else mealie_client.names_of(r, "recipeCategory"))
            mealie_client.set_organizers(slug, tags + kept, [c.strip() for c in cats if c.strip()])
        if body.sourceUrl is not None:
            mealie_client.set_source_url(slug, body.sourceUrl.strip())
        if body.ingredients is not None or body.steps is not None:
            clean = lambda xs: [x.strip() for x in xs if x.strip()]
            mealie_client.fill_recipe(
                slug,
                clean(body.ingredients) if body.ingredients is not None else mealie_client.ingredient_lines(r),
                clean(body.steps) if body.steps is not None else mealie_client.instruction_lines(r))
            db.delete_translation(slug)   # re-made from the new lines on next open
    except requests.RequestException:
        raise ApiError(502, "backend_unavailable", "שגיאה בשמירה.")
    web._clear_cache(slug)
    fresh = mealie_client.get_recipe(slug)
    return _detail(fresh, books.owner_of(recipe_id), lang)


@router.delete("/recipes/{recipe_id}")
def delete_recipe(recipe_id: str, ctx: Ctx = Depends(current)):
    return {"undo": _delete_recipes(ctx, [_owned(ctx, recipe_id)])}


def _delete_recipes(ctx: Ctx, rows: list[dict], collection: Optional[dict] = None,
                    inbox_id: Optional[int] = None) -> int:
    """Out of the app at once, with their comments and places in cookbooks (and with
    the cookbook and the inbox item they came in); out of Mealie only when the
    undo runs out (purge_trash). Returns the undo id."""
    ids = [row["recipe_id"] for row in rows]
    cid = collection["id"] if collection else None
    undo_id = books.to_trash(ctx.user.uid, (collection or (rows or [{"book_key": ""}])[0])["book_key"], [
        ("collections", "id = %s", (cid,)),
        ("book_recipes", "recipe_id = ANY(%s)", (ids,)),
        ("recipe_comments", "recipe_id = ANY(%s)", (ids,)),
        ("collection_recipes", "recipe_id = ANY(%s) OR collection_id = %s", (ids, cid)),
        ("inbox", "id = %s", (inbox_id,)),
    ], ids)
    for row in rows:
        _web()._clear_cache(row["slug"])
        if db.get_state("selected_slug") == row["slug"]:      # it was on the panel
            db.set_states({"selected_slug": "", "page_slug": "", "page_index": 0})
    return undo_id


@router.put("/recipes/{recipe_id}/photo")
async def set_photo(recipe_id: str, photo: UploadFile = File(...), ctx: Ctx = Depends(current)):
    row = _owned(ctx, recipe_id)
    data = await _read_upload(photo)
    if not data:
        raise ApiError(422, "empty", "לא נבחרה תמונה.")
    if not (photo.content_type or "").startswith("image/"):
        raise ApiError(415, "bad_type", "אפשר להעלות רק תמונה.")
    def work():
        r = _get(row)
        try:
            old = (base64.b64encode(mealie_client.fetch_image(recipe_id, "original.webp")[0]).decode()
                   if r.get("image") else None)
            mealie_client.set_recipe_image(r["slug"], data, photo.filename)
            undo_id = books.keep_old(ctx.user.uid, row["book_key"], "photo",
                                     {"recipe_id": recipe_id, "photo": old})
            return {"image": _image(mealie_client.get_recipe(r["slug"])), "undo": undo_id}
        except requests.RequestException:
            raise ApiError(502, "backend_unavailable", "שגיאה בהעלאת התמונה.")

    return await run_in_threadpool(work)


class Rating(BaseModel):
    stars: Optional[float] = None


@router.put("/recipes/{recipe_id}/rating")
def set_rating(recipe_id: str, body: Rating, ctx: Ctx = Depends(current)):
    _owned(ctx, recipe_id)
    stars = None if body.stars is None else _parse_stars(str(body.stars))
    db.set_rating(recipe_id, stars)
    return {"rating": stars}


@router.get("/recipes/{recipe_id}/prices")
def get_prices(recipe_id: str, ctx: Ctx = Depends(current), lang: str = Depends(lang_of)):
    row = _owned(ctx, recipe_id)
    d = _detail(_get(row), row, lang)
    return {"prices": d["prices"], "cost": d["cost"]}


class PriceLine(BaseModel):
    line: str
    price: Optional[str] = None


@router.put("/recipes/{recipe_id}/prices")
def put_prices(recipe_id: str, body: list[PriceLine], ctx: Ctx = Depends(current),
               lang: str = Depends(lang_of)):
    row = _owned(ctx, recipe_id)
    if len(body) > 300:
        raise ApiError(422, "too_many", "יותר מדי שורות.")
    lines = [p.line[:500] for p in body]
    r = _get(row)
    if lang != "he":
        # Sent as shown, in [lang]: saved against the Hebrew line in the same place.
        he = _detail(r, row)["ingredients"]
        if len(he) == len(lines) and [p["line"] for p in _detail(r, row, lang)["prices"]] == lines:
            lines = he
    undo_id = books.keep_old(ctx.user.uid, row["book_key"], "prices",
                             {"recipe_id": recipe_id, "lines": db.get_prices(recipe_id)})
    db.set_prices(recipe_id, [{"line": line, "price": pricing.parse_price(p.price or "")}
                              for line, p in zip(lines, body)])
    d = _detail(r, books.owner_of(recipe_id), lang)
    return {"prices": d["prices"], "cost": d["cost"], "undo": undo_id}


class ShoppingRequest(BaseModel):
    lines: Optional[list[str]] = None     # as shown, so a doubled recipe sends doubled amounts


@router.post("/recipes/{recipe_id}/shopping-list")
def shopping_list(recipe_id: str, body: ShoppingRequest, ctx: Ctx = Depends(current),
                  lang: str = Depends(lang_of)):
    """A link that opens the to-do app's import screen with this recipe's
    groceries, sorted into aisles. The to-do app writes them as whoever is signed
    in there, so this server holds no write access to Firestore."""
    row = _owned(ctx, recipe_id)
    todo = os.environ.get("TODO_APP_URL", "").rstrip("/")
    if not todo:
        raise ApiError(503, "not_configured", "רשימת הקניות לא מוגדרת בשרת.")
    _limit(ctx.user.uid, "ai")
    d = _detail(_get(row), row, lang)
    lines = [str(x) for x in (body.lines or d["ingredients"]) if str(x).strip()][:200]
    try:
        items = _web().ai.grocery_list(lines).items
    except Exception:
        raise ApiError(502, "ai_failed", "שגיאה בהכנת רשימת הקניות.")
    if not items:
        raise ApiError(422, "nothing_to_buy", "לא נמצאו במתכון מצרכים לקנייה.")
    # recipeUrl: the to-do item's "מתוך" opens the recipe (R-4 link, T-4 form).
    payload = json.dumps({"recipe": d["title"], "recipeUrl": f"{APP_URL}/recipe/{recipe_id}",
                          "items": [i.model_dump() for i in items]},
                         ensure_ascii=False)
    books.set_planned(recipe_id, True)          # shopping for it = want to make it
    return {"url": f"{todo}/import#{quote(payload, safe='')}"}


@router.put("/recipes/{recipe_id}/plan", status_code=204)
def plan_recipe(recipe_id: str, at: Optional[datetime] = None, ctx: Ctx = Depends(current)):
    """Want to make it this week: on the home screen's top for 7 days. `at`: since
    when, for undoing "made it"."""
    _owned(ctx, recipe_id)
    books.set_planned(recipe_id, True, at)
    return Response(status_code=204)


@router.delete("/recipes/{recipe_id}/plan", status_code=204)
def unplan_recipe(recipe_id: str, ctx: Ctx = Depends(current)):
    """Made it (or changed our mind)."""
    _owned(ctx, recipe_id)
    books.set_planned(recipe_id, False)
    return Response(status_code=204)


# ---------- routes: the book's own cookbooks ----------

MAX_COLLECTIONS = 200


class CollectionBody(BaseModel):
    title: str


def _collection(ctx: Ctx, collection_id: int) -> dict:
    """A cookbook of the book being viewed; 404 for any other, as for recipes."""
    c = books.collection(collection_id)
    if not c or c["book_key"] != ctx.book["key"]:
        raise ApiError(404, "not_found", "ספר המתכונים לא נמצא.")
    return c


def _title(raw: str) -> str:
    title = " ".join((raw or "").split())
    if not 1 <= len(title) <= 80:
        raise ApiError(422, "bad_title", "שם הספר צריך להיות באורך 1 עד 80 תווים.")
    return title


@router.get("/collections")
def list_collections(ctx: Ctx = Depends(current)):
    rows = books.collections_in(ctx.book["key"])
    if not rows:
        return []
    by_id = {r["id"]: r for r in _book_items(ctx)[0]}   # for the cover photo's signed URL
    return [{"id": c["id"], "title": c["title"], "count": c["count"],
             "cover": _chosen_cover(c) or (_image(by_id[c["cover_recipe"]])
                                          if c["cover_recipe"] in by_id else None),
             "customCover": c["cover_v"] is not None}
            for c in rows]


def _chosen_cover(c: dict) -> Optional[str]:
    if not c["cover_v"]:
        return None
    key = f"collection-{c['id']}"
    return f"{PREFIX}/collections/{c['id']}/cover?v={c['cover_v']}&sig={books.image_sig(key, c['cover_v'])}"


COVER_PX = 800                           # a card on the home screen; sharp on any phone


@router.put("/collections/{collection_id}/cover")
async def set_collection_cover(collection_id: int, photo: UploadFile = File(...),
                               ctx: Ctx = Depends(current)):
    """A photo of your own for the cookbook's cover, shrunk to a small webp."""
    c = _collection(ctx, collection_id)
    data = await _read_upload(photo)
    if not data:
        raise ApiError(422, "empty", "לא נבחרה תמונה.")

    def shrink() -> bytes:
        from PIL import Image, ImageOps, UnidentifiedImageError
        try:
            img = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
            img.thumbnail((COVER_PX, COVER_PX))
            out = io.BytesIO()
            img.convert("RGB").save(out, "WEBP", quality=82)
            return out.getvalue()
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
            raise ApiError(415, "bad_type", "אפשר להעלות רק תמונה (JPG, PNG או WEBP).")

    webp = await run_in_threadpool(shrink)
    undo_id = books.keep_cover(ctx.user.uid, c["id"])
    books.set_cover(c["id"], webp)
    return {"cover": _chosen_cover(books.collection(c["id"])), "undo": undo_id}


@router.delete("/collections/{collection_id}/cover")
def reset_collection_cover(collection_id: int, ctx: Ctx = Depends(current)):
    """Back to the newest recipe's photo."""
    c = _collection(ctx, collection_id)
    undo_id = books.keep_cover(ctx.user.uid, c["id"])
    books.set_cover(c["id"], None)
    return {"undo": undo_id}


@router.get("/collections/{collection_id}/cover")
def collection_cover(collection_id: int, v: str = "", sig: str = ""):
    """Signed like recipe photos: an <img> can't send a token."""
    if not books.image_sig_ok(f"collection-{collection_id}", v, sig):
        return Response(status_code=404)
    row = books.cover(collection_id)
    if not row or row["cover_v"] != v or row["cover"] is None:
        return Response(status_code=404)
    return Response(content=bytes(row["cover"]), media_type="image/webp",
                    headers={"Cache-Control": "private, max-age=31536000, immutable"})


@router.post("/collections", status_code=201)
def create_collection(body: CollectionBody, ctx: Ctx = Depends(current)):
    title = _title(body.title)
    if len(books.collections_in(ctx.book["key"])) >= MAX_COLLECTIONS:
        raise ApiError(422, "too_many", f"אפשר עד {MAX_COLLECTIONS} ספרי מתכונים.")
    c = books.create_collection(ctx.book["key"], title, ctx.user.uid)
    return {"id": c["id"], "title": c["title"], "count": 0, "cover": None}


@router.patch("/collections/{collection_id}")
def rename_collection(collection_id: int, body: CollectionBody, ctx: Ctx = Depends(current)):
    c = _collection(ctx, collection_id)
    title = _title(body.title)
    books.rename_collection(c["id"], title)
    return {"id": c["id"], "title": title}


@router.delete("/collections/{collection_id}")
def delete_collection(collection_id: int, ctx: Ctx = Depends(current)):
    """The cookbook only: its recipes stay in the book."""
    return {"undo": _delete_recipes(ctx, [], _collection(ctx, collection_id))}


@router.put("/collections/{collection_id}/recipes/{recipe_id}", status_code=204)
def add_to_collection(collection_id: int, recipe_id: str, ctx: Ctx = Depends(current)):
    c = _collection(ctx, collection_id)
    if _owned(ctx, recipe_id)["book_key"] != c["book_key"]:
        raise ApiError(404, "not_found", "המתכון לא נמצא.")
    books.add_to_collection(c["id"], recipe_id)
    return Response(status_code=204)


@router.delete("/collections/{collection_id}/recipes/{recipe_id}")
def remove_from_collection(collection_id: int, recipe_id: str, ctx: Ctx = Depends(current)):
    c = _collection(ctx, collection_id)
    return {"undo": books.to_trash(ctx.user.uid, c["book_key"], [
        ("collection_recipes", "collection_id = %s AND recipe_id = %s", (c["id"], recipe_id))])}


# ---------- routes: friends ----------
# Friends are accounts, separate from households: they never see each other's
# books, they only receive copies (spec section 4).

APP_URL = os.environ.get("APP_URL", "https://alex-recipe-book.web.app").rstrip("/")
MAX_SEND = 100                       # recipes in one cookbook sent at once


def _name(u: Optional[dict]) -> str:
    return books.shown_name(u)


def _person(uid: str, chosen: str, aliases: dict, avatar: Optional[int] = None) -> dict:
    """How [uid] shows to the caller: their alias for them, else the name they chose."""
    return {"uid": uid, "name": aliases.get(uid) or chosen, "chosen": chosen,
            "alias": aliases.get(uid, ""), "avatar": avatar}


@router.get("/friends")
def list_friends(mates: bool = False, ctx: Ctx = Depends(current)):
    """Friends; with ?mates=1 also the household (marked "mate"), who share the
    book already: shown, never sent to or removed. Old apps don't ask for them."""
    housemates = books.household_mates(ctx.user.uid)
    aliases = books.aliases_of(ctx.user.uid)
    out = [_person(f["uid"], _name(f), aliases, f["avatar"]) for f in books.friends_of(ctx.user.uid)
           if f["uid"] not in housemates]
    if mates:
        for uid in sorted(housemates):
            u = books.user(uid)
            out.append({**_person(uid, _name(u) or _auth_name(uid), aliases, (u or {}).get("avatar")),
                        "mate": True})
    return out


class AliasBody(BaseModel):
    alias: str = ""


@router.put("/friends/{uid}/alias", status_code=204)
def set_alias(uid: str, body: AliasBody, ctx: Ctx = Depends(current)):
    """A name for a friend or housemate that only the caller sees; '' removes it."""
    if not (books.are_friends(ctx.user.uid, uid) or uid in books.household_mates(ctx.user.uid)):
        raise ApiError(404, "not_found", "החבר לא נמצא.")
    books.set_alias(ctx.user.uid, uid, " ".join(body.alias.split())[:40])
    return Response(status_code=204)


def _auth_name(uid: str) -> str:
    """A housemate who never opened the recipe book: their Google name."""
    try:
        u = accounts.auth_user(uid)
    except Exception:
        return ""
    return (u.name or u.email) if u else ""


@router.post("/friends/invites", status_code=201)
def create_invite(ctx: Ctx = Depends(current)):
    _limit(ctx.user.uid, "invite")
    token, expires = books.create_invite(ctx.user.uid)
    return {"url": f"{APP_URL}/invite/{token}", "expiresAt": expires.isoformat()}


@router.post("/friends/invites/{token}/accept")
def accept_invite(token: str, authorization: str = Header("")):
    """Open to any signed-in account: accepting is what lets a newcomer in."""
    user = _verified(authorization)
    _limit(user.uid, "invite")
    books.touch_user(user)
    if books.invite_from(token[:100]) in books.household_mates(user.uid):
        raise ApiError(422, "same_household",
                       "אתם כבר באותו בית, אז הספר כבר משותף לכם. אין צורך בחברות.")
    inviter = books.accept_invite(token[:100], user.uid)
    if not inviter:
        raise ApiError(404, "invite_invalid",
                       "הקישור לא תקף: אולי פג תוקפו או שכבר השתמשו בו. בקשו קישור חדש.")
    books.mirror_friends(user.uid, inviter)
    return {"uid": inviter, "name": _name(books.user(inviter))}


class ListInvite(BaseModel):
    inviteId: str


@router.post("/friends/from-invite")
def friend_from_invite(body: ListInvite, authorization: str = Header("")):
    """The to-do app, right after someone joined a list through a link: the
    two become friends in both apps. Being in the list's members is the proof
    they really used the link. Open to any signed-in account, like accept."""
    user = _verified(authorization)
    _limit(user.uid, "invite")
    books.touch_user(user)
    invalid = ApiError(404, "invite_invalid", "ההזמנה לא נמצאה.")
    try:
        iid = body.inviteId.strip()
        inv = accounts.read_doc("invites", iid) if iid and "/" not in iid else None
        if not inv or inv.get("kind") != "list" or not inv.get("createdBy") or not inv.get("targetId"):
            raise invalid
        lst = accounts.read_doc("lists", str(inv["targetId"])) or {}
        if user.uid not in (lst.get("memberUids") or []):
            raise invalid
        inviter_uid = str(inv["createdBy"])
        # Yourself, or a housemate (friends already, through the household): nothing to do.
        if inviter_uid == user.uid or inviter_uid in books.household_mates(user.uid):
            return {"uid": inviter_uid, "name": _name(books.user(inviter_uid))}
        inviter = books.user(inviter_uid)
        inviter = (accounts.User(inviter["uid"], inviter["email"], inviter["name"]) if inviter
                   else accounts.auth_user(inviter_uid))
    except ApiError:
        raise
    except Exception:
        raise ApiError(503, "accounts_unavailable", "לא הצלחתי לבדוק את ההזמנה כרגע. נסו שוב מאוחר יותר.")
    if not inviter:
        raise invalid
    books.befriend(user.uid, inviter)
    books.mirror_friends(user.uid, inviter_uid)
    return {"uid": inviter_uid, "name": _name(books.user(inviter_uid))}


@router.delete("/friends/{uid}", status_code=204)
def remove_friend(uid: str, ctx: Ctx = Depends(current)):
    books.unfriend(ctx.user.uid, uid)
    books.mirror_friends(ctx.user.uid, uid)
    return Response(status_code=204)


class SendBody(BaseModel):
    to: str
    note: str = ""                       # shown to the friend; starts the conversation


def _note(raw: str) -> str:
    note = raw.strip()
    if len(note) > MAX_COMMENT:
        raise ApiError(422, "too_long", f"עד {MAX_COMMENT} תווים.")
    return note


def _friend_book(ctx: Ctx, to_uid: str) -> str:
    """The book a friend receives into: their first, as /me defaults to."""
    f = (books.user(to_uid) if books.are_friends(ctx.user.uid, to_uid)
         and to_uid not in books.household_mates(ctx.user.uid) else None)
    if not f:
        raise ApiError(404, "not_friend", "החבר לא נמצא.")
    try:
        return books.books_for(accounts.User(f["uid"], f["email"], f["name"]))[0]["key"]
    except books.HouseholdsUnavailable:
        raise ApiError(503, "accounts_unavailable", "לא הצלחתי לבדוק את החשבון של החבר כרגע. נסו שוב מאוחר יותר.")


def _copy(row: dict, dest_key: str, from_uid: str, to_uid: Optional[str]) -> tuple[str, str]:
    """Copies a recipe into another book with its photo, Hebrew and prices, so
    the copy costs no Claude call. Returns (new id, Hebrew title). [to_uid]
    None: a copy into one of the caller's own books, not sent to anyone."""
    r = _get(row)
    try:
        new = mealie_client.get_recipe(mealie_client.duplicate_recipe(r["slug"], r["name"]))
    except requests.RequestException:
        raise ApiError(502, "backend_unavailable", "שגיאה בהעתקת המתכון.")
    books.claim_copy(new["id"], new["slug"], dest_key, from_uid,
                     row["recipe_id"] if to_uid else None, to_uid)
    tr = db.get_translation(r["slug"])
    if tr:
        # Stamped with the copy's own updatedAt, or it would look stale and be redone.
        db.upsert_translation(new["slug"], tr["title_he"], tr["ingredients_he"], tr["steps_he"],
                              tr["servings"], tr["time_minutes"],
                              new.get("updatedAt") or new.get("dateUpdated"))
        for code in LANGS:                   # the same Hebrew: its translations hold too
            if lt := db.get_lang(r["slug"], code):
                db.upsert_lang(new["slug"], code, lt["title"], lt["he_hash"], lt["ingredients"],
                               lt["steps"], lt["servings"], lt["time_text"])
    prices = db.get_prices(row["recipe_id"])
    if prices:
        db.set_prices(new["id"], prices)
    return new["id"], tr["title_he"] if tr else r.get("name", "")


class CopyBody(BaseModel):
    book: str


@router.post("/recipes/{recipe_id}/copy", status_code=201)
def copy_recipe(recipe_id: str, body: CopyBody, ctx: Ctx = Depends(current)):
    """A copy into another book the caller is in (a shared one, or back)."""
    row = _owned(ctx, recipe_id)
    if body.book not in ctx.keys or body.book == row["book_key"]:
        raise ApiError(404, "not_found", "הספר לא נמצא.")
    _limit(ctx.user.uid, "send")
    new_id, _ = _copy(row, body.book, ctx.user.uid, None)
    return {"id": new_id}


# ---------- routes: shared books ----------

class BookBody(BaseModel):
    title: str


class MemberBody(BaseModel):
    uid: str


def _shared(ctx: Ctx, key: str) -> dict:
    b = next((b for b in ctx.books if b["key"] == key and b["kind"] == "shared"), None)
    if not b:
        raise ApiError(404, "not_found", "הספר לא נמצא.")
    return b


@router.post("/books", status_code=201)
def create_book(body: BookBody, ctx: Ctx = Depends(current)):
    _limit(ctx.user.uid, "invite")
    return {"key": books.create_shared(_title(body.title), ctx.user.uid)}


@router.patch("/books/{key}", status_code=204)
def rename_book(key: str, body: BookBody, ctx: Ctx = Depends(current)):
    books.rename_book(_shared(ctx, key)["key"], _title(body.title))
    return Response(status_code=204)


@router.post("/books/{key}/members", status_code=204)
def add_member(key: str, body: MemberBody, ctx: Ctx = Depends(current)):
    """Any member adds someone they know: a friend or someone in their household."""
    b = _shared(ctx, key)
    if not (books.user(body.uid) and (books.are_friends(ctx.user.uid, body.uid)
                                      or body.uid in books.household_mates(ctx.user.uid))):
        raise ApiError(404, "not_friend", "החבר לא נמצא.")
    _limit(ctx.user.uid, "invite")
    books.add_member(b["key"], body.uid, ctx.user.uid)
    return Response(status_code=204)


@router.delete("/books/{key}/members/me", status_code=204)
def leave_book(key: str, ctx: Ctx = Depends(current)):
    books.remove_member(_shared(ctx, key)["key"], ctx.user.uid)
    return Response(status_code=204)


@router.post("/recipes/{recipe_id}/send", status_code=201)
def send_recipe(recipe_id: str, body: SendBody, ctx: Ctx = Depends(current)):
    row = _owned(ctx, recipe_id)
    dest = _friend_book(ctx, body.to)
    note = _note(body.note)
    _limit(ctx.user.uid, "send")
    new_id, title = _copy(row, dest, ctx.user.uid, body.to)
    if note:
        books.add_comment(new_id, ctx.user.uid, note)
    books.add_to_inbox(body.to, ctx.user.uid, dest, title, [new_id], note=note)
    _tell_sent(ctx, body.to, "recipe", title, note, books.owner_of(new_id)["slug"])
    return {"sent": 1}


def _tell_sent(ctx: Ctx, to_uid: str, what: str, title: str, note: str,
               slug: Optional[str] = None):
    """[what] is "recipe" or "book"; [slug] the recipe's, for its name in their language."""
    lang, aliases = _reader(to_uid)
    sender = aliases.get(ctx.user.uid) or _name(books.user(ctx.user.uid)) or ctx.user.email
    title = (_title_in(slug, lang) if slug else "") or _term(lang, title)
    push.notify({to_uid}, "inbox", PUSH_TEXT[what][lang].format(sender),
                f"{title}: {note}" if note else title, {"inbox": "1"})


@router.post("/collections/{collection_id}/send", status_code=201)
def send_collection(collection_id: int, body: SendBody, ctx: Ctx = Depends(current)):
    """A copy of the cookbook and every recipe in it; later changes don't follow."""
    c = _collection(ctx, collection_id)
    dest = _friend_book(ctx, body.to)
    ids = books.collection_recipe_ids(c["id"])
    if not ids:
        raise ApiError(422, "empty", "הספר ריק. הוסיפו לו מתכונים לפני השליחה.")
    if len(ids) > MAX_SEND:
        raise ApiError(422, "too_many", f"אפשר לשלוח ספר של עד {MAX_SEND} מתכונים.")
    if len(books.collections_in(dest)) >= MAX_COLLECTIONS:
        raise ApiError(422, "too_many", "לחבר כבר יש יותר מדי ספרי מתכונים.")
    note = _note(body.note)
    _limit(ctx.user.uid, "send")
    copy_of = books.create_collection(dest, c["title"], ctx.user.uid)
    copies: list[str] = []
    try:
        for rid in ids:
            new_id, _ = _copy(books.owner_of(rid), dest, ctx.user.uid, body.to)
            books.add_to_collection(copy_of["id"], new_id)
            copies.append(new_id)
    finally:
        # Even after a failure part way, what was copied shows up in the
        # friend's inbox, where "discard" can remove it.
        books.add_to_inbox(body.to, ctx.user.uid, dest, c["title"], copies, copy_of["id"], note)
        if copies:
            _tell_sent(ctx, body.to, "book", c["title"], note)
    return {"sent": len(copies)}


# ---------- routes: comments ----------
# A recipe's comments are seen by its book. A copy's comments are also the
# conversation with whoever sent it: the sender's book sees them on the
# original, one thread per copy, and can answer there.

MAX_COMMENT = 1000


class CommentBody(BaseModel):
    body: str
    thread: Optional[str] = None         # a copy of this recipe: answer in its conversation
    kind: Literal["comment", "suggestion"] = "comment"


def _comment_out(c: dict, ctx: Ctx, aliases: Optional[dict] = None) -> dict:
    if aliases is None:
        aliases = books.aliases_of(ctx.user.uid)
    return {"id": c["id"], "author": aliases.get(c["uid"]) or c["author"], "body": c["body"],
            "uid": c["uid"], "avatar": c.get("avatar"), "kind": c["kind"],
            "mine": c["uid"] == ctx.user.uid, "createdAt": c["created_at"].isoformat()}


@router.get("/recipes/{recipe_id}/comments")
def comments(recipe_id: str, ctx: Ctx = Depends(current)):
    row = _owned(ctx, recipe_id)
    copies = [c for c in books.copies_of(recipe_id) if c["recipe_id"] != recipe_id]
    aliases = books.aliases_of(ctx.user.uid)
    by_recipe: dict[str, list] = defaultdict(list)
    for c in books.comments_on([recipe_id] + [c["recipe_id"] for c in copies]):
        by_recipe[c["recipe_id"]].append(_comment_out(c, ctx, aliases))
    sender = books.user(row["added_by_uid"]) if row.get("copied_from") else None
    return {
        "comments": by_recipe[recipe_id],
        # On a copy: who sent it, who also reads these comments.
        "sentBy": (aliases.get(sender["uid"]) or _name(sender)) if sender else None,
        "threads": [{"copyId": c["recipe_id"],
                     "friend": aliases.get(c["sent_to"] or "") or _name(books.user(c["sent_to"] or "")),
                     "comments": by_recipe[c["recipe_id"]]} for c in copies],
    }


@router.post("/recipes/{recipe_id}/comments", status_code=201)
def add_comment(recipe_id: str, body: CommentBody, ctx: Ctx = Depends(current)):
    _owned(ctx, recipe_id)
    text = body.body.strip()
    if not 1 <= len(text) <= MAX_COMMENT:
        raise ApiError(422, "bad_comment", f"תגובה של 1 עד {MAX_COMMENT} תווים.")
    target = recipe_id
    if body.thread:
        copy = books.owner_of(body.thread)
        if not copy or copy["copied_from"] != recipe_id:
            raise ApiError(404, "not_found", "השיחה לא נמצאה.")
        target = copy["recipe_id"]
    _limit(ctx.user.uid, "comment")
    cid = books.add_comment(target, ctx.user.uid, text, body.kind)
    _tell_comment(ctx, target, text)
    return _comment_out(next(c for c in books.comments_on([target]) if c["id"] == cid), ctx)


def _tell_comment(ctx: Ctx, target: str, text: str):
    """Everyone who reads the comment: the recipe's book, and on a copy also
    the sender's book, where it shows as the conversation. Opens the recipe
    each of them has: the copy for its book, the original for the sender's."""
    row = books.owner_of(target)
    original = books.owner_of(row["copied_from"]) if row.get("copied_from") else None
    who = _name(books.user(ctx.user.uid)) or ctx.user.email
    tr = db.get_translation(row["slug"])
    for r in [row] + ([original] if original else []):
        uids = push.readers(r["book_key"]) - {ctx.user.uid}
        if r is not row:
            uids -= push.readers(row["book_key"])   # in both books: one push is enough
        for uid in uids:
            lang, aliases = _reader(uid)
            title = _title_in(row["slug"], lang, tr) or PUSH_TEXT["the_recipe"][lang]
            push.notify({uid}, "comments",
                        PUSH_TEXT["comment"][lang].format(aliases.get(ctx.user.uid) or who, title),
                        text, {"recipe": r["recipe_id"], "title": title})


@router.delete("/comments/{comment_id}")
def delete_comment(comment_id: int, ctx: Ctx = Depends(current)):
    """Your own comments only."""
    c = books.comment(comment_id)
    if not c or c["uid"] != ctx.user.uid:
        raise ApiError(404, "not_found", "התגובה לא נמצאה.")
    return {"undo": books.to_trash(ctx.user.uid, "", [("recipe_comments", "id = %s", (c["id"],))])}


# ---------- routes: inbox ----------

def _inbox_item(ctx: Ctx, item_id: int) -> dict:
    i = books.inbox_item(item_id)
    if not i or i["to_uid"] != ctx.user.uid:
        raise ApiError(404, "not_found", "הפריט לא נמצא.")
    return i


@router.get("/inbox")
def inbox(ctx: Ctx = Depends(current)):
    aliases = books.aliases_of(ctx.user.uid)
    return [{
        "id": i["id"], "from": aliases.get(i["from_uid"]) or i["from_name"], "title": i["title"],
        "note": i["note"],
        "count": len(i["recipe_ids"]),
        "recipeId": None if i["collection_id"] or not i["recipe_ids"] else i["recipe_ids"][0],
        "collectionId": i["collection_id"],
        "createdAt": i["created_at"].isoformat(),
    } for i in books.inbox_for(ctx.user.uid)]


@router.post("/inbox/{item_id}/keep")
def keep(item_id: int, ctx: Ctx = Depends(current)):
    return {"undo": _delete_recipes(ctx, [], inbox_id=_inbox_item(ctx, item_id)["id"])}


@router.post("/inbox/{item_id}/discard")
def discard(item_id: int, ctx: Ctx = Depends(current)):
    """Deletes the copies (and the cookbook copy) this item brought."""
    i = _inbox_item(ctx, item_id)
    c = books.collection(i["collection_id"]) if i["collection_id"] else None
    rows = [row for rid in i["recipe_ids"]             # already gone is fine
            if (row := books.owner_of(rid)) and row["book_key"] in ctx.keys]
    return {"undo": _delete_recipes(ctx, rows, c if c and c["book_key"] in ctx.keys else None, i["id"])}


# ---------- routes: the panels and their calendars ----------
# One server, a few panels (one per household). A panel says which it is with
# ?panel=<id> (the first one sends none: id ""), and its state lives under that
# id (db.panel, db.PANEL_KEYS). Only the book a panel is linked to may see or
# change it: the calendar feed URLs are private addresses.

MAX_CALENDARS = 10
PAIR_MINUTES = 30
PANEL_ID = re.compile(r"[a-z0-9-]{1,32}")


def panel_owner() -> str:
    """The book the current panel belongs to; "" while it waits to be linked.
    Before linking existed the first panel was the orphan book's, so unset
    means that for it; any other panel starts unlinked."""
    owner = db.get_state("panel_book")
    if owner is None:
        owner = "" if db.panel.get() else db.get_state("orphan_book") or ""
        db.set_state("panel_book", owner)
    return owner


def panels() -> list[str]:
    """Every panel that has called in."""
    return [""] + json.loads(db.get_state("panels") or "[]")


def _register(panel_id: str):
    known = panels()
    if panel_id not in known:
        db.set_state("panels", json.dumps(known[1:] + [panel_id]))


def book_panel(book_key: str) -> Optional[str]:
    """The panel linked to this book, if any."""
    for p in panels():
        with db.on_panel(p):
            if panel_owner() == book_key:
                return p
    return None


def pair_code() -> str:
    """The code an unlinked panel shows. A press after it expires shows a new one."""
    from datetime import datetime, timedelta, timezone
    import secrets
    now = datetime.now(timezone.utc)
    code, until = db.get_state("panel_pair_code"), db.get_state("panel_pair_until")
    if not code or not until or datetime.fromisoformat(until) <= now:
        code = f"{secrets.randbelow(10 ** 6):06d}"
        db.set_states({"panel_pair_code": code,
                       "panel_pair_until": (now + timedelta(minutes=PAIR_MINUTES)).isoformat()})
    return code


def _live_code() -> str:
    """The code on show, or "" when there is none or it has expired."""
    from datetime import datetime, timezone
    code, until = db.get_state("panel_pair_code"), db.get_state("panel_pair_until")
    live = code and until and datetime.fromisoformat(until) > datetime.now(timezone.utc)
    return code if live else ""


def _code_ok(given: str) -> bool:
    import hmac
    code = _live_code()
    return bool(code and hmac.compare_digest(code, "".join(given.split())))


def start_pairing():
    """A long press on the panel's KEY1: it leaves its household and shows a
    fresh code until someone links it again, from this book or another."""
    owner = panel_owner()
    if owner:
        db.set_states({"panel_book": "", "panel_prev_book": owner})
    db.set_states({"panel_pair_code": "", "panel_pair_until": ""})


_pair_png_cache: dict = {}


def pair_png() -> Optional[bytes]:
    code = pair_code()
    if code not in _pair_png_cache:
        web = _web()
        try:
            import segno
            qr = segno.make(f"{APP_URL}/panel/{code}", error="m").svg_inline(scale=6, border=2)
            png = web.render.render_error_png(
                f"{code[:3]} {code[3:]}", "סרקו את הקוד, או הקלידו את המספר באפליקציה: "
                "הגדרות ← המסך ← חיבור מסך.",
                f"הקוד תקף {PAIR_MINUTES} דקות, ולחיצה על כפתור אחרי זה מציגה קוד חדש.",
                style=web._style(), qr=qr)
        except Exception:
            return None
        _pair_png_cache.clear()
        _pair_png_cache[code] = png
    return _pair_png_cache[code]


def _panel_book(ctx: Ctx) -> str:
    p = book_panel(ctx.book["key"])
    if p is None:
        raise ApiError(404, "not_found", "המסך לא מחובר לספר הזה.")
    return p


class PairBody(BaseModel):
    code: str


@router.get("/panel")
def panel(ctx: Ctx = Depends(current)):
    """Whether this book has a panel; if so also its battery, display style and
    whether the idle screen is queued (the web settings page's controls)."""
    p = book_panel(ctx.book["key"])
    if p is None:
        return {"state": "free"}
    with db.on_panel(p):
        return _panel_view()


def _panel_view() -> dict:
    import fonts
    web = _web()
    style = web._style()
    return {"state": "mine", "battery": web._battery_view(),
            "last_seen_at": db.get_state("last_seen_at"),
            "idle_queued": db.get_state("force_idle") == "1",
            "message": web.message_view(),
            "font": style["font"], "scale": style["scale"],
            # The screen settings: {key: value}; what each key allows is in app.DISPLAY.
            "display": style["display"],
            "displayOptions": {k: list(v) for k, v in web.DISPLAY.items()},
            "fonts": [{"key": k, "label": v[0]} for k, v in fonts.FONTS.items()],
            "scales": [{"key": k, "label": v} for k, v in fonts.SCALES.items()]}


class StyleBody(BaseModel):
    font: str = ""
    scale: str = ""
    display: dict[str, str] = {}            # only the keys that change


@router.patch("/panel")
def set_panel_style(body: StyleBody, ctx: Ctx = Depends(current)):
    import fonts
    p = _panel_book(ctx)
    if (body.font and body.font not in fonts.FONTS) or (body.scale and body.scale not in fonts.SCALES):
        raise ApiError(422, "bad_style", "אין גופן או גודל כזה.")
    allowed = _web().DISPLAY
    if any(body.display.get(k) not in allowed.get(k, ()) for k in body.display):
        raise ApiError(422, "bad_style", "אין הגדרה כזו למסך.")
    with db.on_panel(p):
        _web()._apply_style(body.font, body.scale, body.display)
        return _panel_view()


@router.post("/panel/idle", status_code=204)
def queue_idle(ctx: Ctx = Depends(current)):
    """The idle screen on the panel's next wake (it sleeps; nothing can be pushed)."""
    with db.on_panel(_panel_book(ctx)):
        _web()._queue_idle()
    return Response(status_code=204)


async def _message_png(ctx: Ctx, text: str, photo: Optional[UploadFile], font: str,
                       size: int, bold: bool, fill: bool = False, crop: str = "",
                       nobg: bool = False, mask: Optional[UploadFile] = None) -> tuple[str, bytes]:
    """(panel, the picture) for a message: the text in its font and size, or the photo
    (`crop` "x,y,w,h" as fractions of it, chosen in the app; `nobg` cuts the subject out,
    `mask` an image of what to keep, white, fixed by hand in the app)."""
    import fonts
    data = await _read_upload(photo)
    mask_data = await _read_upload(mask)
    text = text.strip()[:500]
    if not data and not text:
        raise ApiError(422, "empty", "כתבו טקסט או בחרו תמונה.")
    if (font and font not in fonts.FONTS) or not 0 <= size <= 200:
        raise ApiError(422, "bad_style", "אין גופן או גודל כזה.")
    box = None
    if crop:
        try:
            box = tuple(float(v) for v in crop.split(","))
        except ValueError:
            box = ()
        # NaN fails every comparison, so it lands here too
        if len(box) != 4 or not all(-20 <= v <= 20 for v in box) or min(box[2:]) < 0.01:
            raise ApiError(422, "bad_crop", "החיתוך של התמונה לא תקין.")
    p = _panel_book(ctx)

    def work():
        from PIL import Image, UnidentifiedImageError
        import render
        try:
            return (render.render_photo_png(data, fill, box, nobg, mask_data) if data
                    else render.render_message_png(text, font=font, size=size, bold=bold))
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
            raise ApiError(415, "bad_type", "את התמונה הזו אי אפשר לקרוא. שלחו JPG, PNG, WebP או HEIC.")
    return p, await run_in_threadpool(work)


@router.post("/panel/message", status_code=204)
async def panel_message(seconds: int = Form(...), text: str = Form(""),
                        photo: Optional[UploadFile] = File(None), font: str = Form(""),
                        size: int = Form(0), bold: bool = Form(True), fill: bool = Form(False),
                        crop: str = Form(""), nobg: bool = Form(False),
                        mask: Optional[UploadFile] = File(None), ctx: Ctx = Depends(current)):
    """Text or a photo on the panel for `seconds`, then back to what it showed.
    It appears on the panel's next wake (a button, or its 30-minute timer).
    Text: `font` a fonts.FONTS key, `size` px (0: as large as fits), `bold`.
    Photo: `crop` "x,y,w,h" (fractions; may reach past the edges: white), else
    `fill` crops it to the whole screen or it fits whole with white bars;
    `nobg` replaces its background with white, or `mask` (white = keep) does."""
    lo, hi = _web().MESSAGE_SECONDS
    if not lo <= seconds <= hi:
        raise ApiError(422, "bad_seconds", "משך ההצגה: בין 5 שניות ל-24 שעות.")
    p, png = await _message_png(ctx, text, photo, font, size, bold, fill, crop, nobg, mask)
    with db.on_panel(p):
        _web().queue_message(png, seconds)
    return Response(status_code=204)


@router.post("/panel/message/preview")
async def panel_message_preview(text: str = Form(""), photo: Optional[UploadFile] = File(None),
                                font: str = Form(""), size: int = Form(0), bold: bool = Form(True),
                                fill: bool = Form(False), crop: str = Form(""), nobg: bool = Form(False),
                                mask: Optional[UploadFile] = File(None), ctx: Ctx = Depends(current)):
    """Exactly what the panel would show for these fields (800x480, black and white)."""
    _, png = await _message_png(ctx, text, photo, font, size, bold, fill, crop, nobg, mask)
    return Response(content=png, media_type="image/png")


@router.post("/panel/message/mask")
async def panel_message_mask(photo: UploadFile = File(...), ctx: Ctx = Depends(current)):
    """The model's guess at what to keep in `photo` (grey PNG, white = keep, at most
    1024 px a side), for the app to fix by hand and send back as `mask`."""
    _panel_book(ctx)
    data = await _read_upload(photo)
    if not data:
        raise ApiError(422, "empty", "בחרו תמונה.")

    def work():
        from PIL import Image, UnidentifiedImageError
        import render
        try:
            return render.subject_mask_png(data)
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
            raise ApiError(415, "bad_type", "את התמונה הזו אי אפשר לקרוא. שלחו JPG, PNG, WebP או HEIC.")
    return Response(content=await run_in_threadpool(work), media_type="image/png")


@router.delete("/panel/message", status_code=204)
def cancel_panel_message(ctx: Ctx = Depends(current)):
    """Drops a message that hasn't reached the panel yet (one on show ends on its own)."""
    with db.on_panel(_panel_book(ctx)):
        if db.get_state("msg_state") == "queued":
            db.set_states({"msg_state": "", "msg_png": ""})
    return Response(status_code=204)


@router.post("/panel/link")
def link_panel(body: PairBody, ctx: Ctx = Depends(current)):
    """Links the panel showing this code to the current book. A household has
    one panel: the one it had before goes back to waiting for a code."""
    _limit(ctx.user.uid, "invite")               # a 6-digit code: few guesses allowed
    key = ctx.book["key"]

    def waiting_with_code(p):
        with db.on_panel(p):
            return not panel_owner() and _code_ok(body.code)
    target = next((p for p in panels() if waiting_with_code(p)), None)
    if target is None:
        raise ApiError(422, "bad_code", "הקוד לא נכון או שפג תוקפו. לחצו על הכפתור במסך לקוד חדש.")
    old = book_panel(key)
    if old is not None:
        with db.on_panel(old):
            db.set_states({"panel_book": "", "panel_prev_book": key})
    with db.on_panel(target):
        if db.get_state("panel_prev_book") != key:
            # Another household's panel: its private calendar addresses and its
            # chosen recipe don't come along.
            db.set_states({"calendars": "[]", "selected_slug": "", "page_slug": "", "page_index": 0})
        db.set_states({"panel_book": key, "panel_pair_code": "", "panel_pair_until": ""})
    return {"state": "mine"}


@router.delete("/panel", status_code=204)
def unlink_panel(ctx: Ctx = Depends(current)):
    with db.on_panel(_panel_book(ctx)):
        db.set_states({"panel_book": "", "panel_prev_book": ctx.book["key"]})
    return Response(status_code=204)


class ShowBody(BaseModel):
    scale: float = 1  # 0.5 = half


@router.post("/recipes/{recipe_id}/show", status_code=204)
def show_on_panel(recipe_id: str, body: ShowBody = ShowBody(), ctx: Ctx = Depends(current)):
    """Puts a recipe on the panel; the next button press shows it. Only the
    book the panel is linked to may, so nobody else can draw on it."""
    row = _owned(ctx, recipe_id)
    p = book_panel(ctx.book["key"])
    if p is None:
        raise ApiError(409, "no_panel", "אין מסך שמחובר לספר הזה. מחברים אותו בהגדרות ← המסך.")
    with db.on_panel(p):
        # Before _select, so its warm-up renders at this scale (as the LAN picker does).
        db.set_states({"recipe_scale": _web()._clamp_scale(body.scale)})
        _web()._select(_get(row)["slug"])
    books.set_planned(recipe_id, False)          # on the panel = being made now
    return Response(status_code=204)


def _feeds(ctx: Ctx) -> list[dict]:
    with db.on_panel(_panel_book(ctx)):
        return _web()._calendars()


def _save_feeds(ctx: Ctx, cals: list[dict]):
    with db.on_panel(_panel_book(ctx)):
        _web()._save_calendars(cals)


def _calendar_index(ctx: Ctx, index: int) -> list[dict]:
    cals = _feeds(ctx)
    if not 0 <= index < len(cals):
        raise ApiError(404, "not_found", "היומן לא נמצא.")
    return cals


class CalendarBody(BaseModel):
    name: str = ""
    url: str = ""


@router.get("/calendars")
def list_calendars(ctx: Ctx = Depends(current)):
    """Each feed with how many events it has in the next 30 days: a feed can be
    reachable and valid yet empty, which "connected" would hide."""
    import ambient
    from concurrent.futures import ThreadPoolExecutor

    def check(c):
        try:
            return ambient.count_upcoming(c["url"]), ""
        except Exception:
            return None, "לא הצלחתי לקרוא את היומן"

    cals = _feeds(ctx)
    with ThreadPoolExecutor(max_workers=5) as pool:
        checks = list(pool.map(check, cals))
    return [{"index": i, "name": c["name"], "shade": c["shade"],
             "host": urlparse(c["url"]).hostname or "",
             "upcoming": n, "error": err}
            for i, (c, (n, err)) in enumerate(zip(cals, checks))]


@router.post("/calendars", status_code=201)
def add_calendar(body: CalendarBody, ctx: Ctx = Depends(current)):
    import ambient
    url = body.url.strip()
    if url.startswith("webcal://"):          # what "subscribe" links usually are
        url = "https://" + url[len("webcal://"):]
    if not url.startswith(("https://", "http://")):
        raise ApiError(422, "bad_url", "צריך כתובת יומן (ICS) מלאה שמתחילה ב-https.")
    cals = _feeds(ctx)
    if any(c["url"] == url for c in cals):
        raise ApiError(422, "duplicate", "היומן הזה כבר מוגדר.")
    if len(cals) >= MAX_CALENDARS:
        raise ApiError(422, "too_many", f"אפשר עד {MAX_CALENDARS} יומנים.")
    try:
        upcoming = ambient.count_upcoming(url)
    except Exception:
        raise ApiError(422, "bad_feed", "לא הצלחתי לקרוא יומן בכתובת הזו. צריך את כתובת ה-ICS.")
    name = " ".join(body.name.split())[:40] or ambient.calendar_name(url)
    _save_feeds(ctx, cals + [{"name": name, "url": url}])
    return {"index": len(cals), "name": name, "upcoming": upcoming}


@router.patch("/calendars/{index}")
def rename_calendar(index: int, body: CalendarBody, ctx: Ctx = Depends(current)):
    cals = _calendar_index(ctx, index)
    name = " ".join(body.name.split())[:40]
    if not name:
        raise ApiError(422, "bad_title", "צריך שם ליומן.")
    cals[index]["name"] = name
    _save_feeds(ctx, cals)
    return {"index": index, "name": name}


@router.delete("/calendars/{index}")
def delete_calendar(index: int, ctx: Ctx = Depends(current)):
    cals = _calendar_index(ctx, index)
    undo_id = _keep_item(ctx, "calendar", index, cals.pop(index))
    _save_feeds(ctx, cals)
    return {"undo": undo_id}


def _keep_item(ctx: Ctx, kind: str, index: int, item) -> int:
    return books.keep_old(ctx.user.uid, ctx.book["key"], kind,
                          {"panel": _panel_book(ctx), "index": index, "item": item})


# ---------- routes: the rest screen's quotes ----------
# Entered in the app; the rest screen shows one after the date, a new one each
# day or on "another quote".

MAX_QUOTES = 300


class QuoteBody(BaseModel):
    text: str = ""


def _quotes_view() -> dict:
    web = _web()
    return {"quotes": web._quotes(), "today": web._quote(), "max": web.MAX_QUOTE_CHARS}


def _quote_text(body: QuoteBody) -> str:
    text = " ".join(body.text.split())
    if not text:
        raise ApiError(422, "empty", "כתבו ציטוט.")
    if len(text) > _web().MAX_QUOTE_CHARS:
        raise ApiError(422, "too_long", f"ציטוט עד {_web().MAX_QUOTE_CHARS} תווים.")
    return text


def _quote_index(index: int) -> list[str]:
    items = _web()._quotes()
    if not 0 <= index < len(items):
        raise ApiError(404, "not_found", "הציטוט לא נמצא.")
    return items


@router.get("/quotes")
def list_quotes(ctx: Ctx = Depends(current)):
    with db.on_panel(_panel_book(ctx)):
        return _quotes_view()


@router.post("/quotes", status_code=201)
def add_quote(body: QuoteBody, ctx: Ctx = Depends(current)):
    text = _quote_text(body)
    with db.on_panel(_panel_book(ctx)):
        items = _web()._quotes()
        if text in items:
            raise ApiError(422, "duplicate", "הציטוט הזה כבר ברשימה.")
        if len(items) >= MAX_QUOTES:
            raise ApiError(422, "too_many", f"אפשר עד {MAX_QUOTES} ציטוטים.")
        _web()._save_quotes(items + [text])
        return _quotes_view()


@router.patch("/quotes/{index}")
def edit_quote(index: int, body: QuoteBody, ctx: Ctx = Depends(current)):
    text = _quote_text(body)
    with db.on_panel(_panel_book(ctx)):
        items = _quote_index(index)
        items[index] = text
        _web()._save_quotes(items)
        return _quotes_view()


@router.delete("/quotes/{index}")
def delete_quote(index: int, ctx: Ctx = Depends(current)):
    with db.on_panel(_panel_book(ctx)):
        items = _quote_index(index)
        undo_id = _keep_item(ctx, "quote", index, items.pop(index))
        _web()._save_quotes(items)
        return {**_quotes_view(), "undo": undo_id}


@router.post("/quotes/next")
def next_quote(ctx: Ctx = Depends(current)):
    """Another quote now. The panel sleeps, so a rest screen already up is
    redrawn on its next wake (as "show the rest screen" does)."""
    with db.on_panel(_panel_book(ctx)):
        web = _web()
        web._quote(new=True)
        web._idle_cache.pop(db.panel.get(), None)
        if db.get_state("showing") == "idle":
            web._queue_idle()
        return _quotes_view()

# ---------- routes: images (signed, no bearer: <img> can't send one) ----------

@router.get("/images/{recipe_id}")
def image(recipe_id: str, v: str = "", sig: str = ""):
    if not books.image_sig_ok(recipe_id, v, sig):
        return Response(status_code=404)
    try:
        data, content_type = mealie_client.fetch_image(recipe_id)
    except requests.RequestException:
        return Response(status_code=404)
    # The URL changes whenever the photo does (v), so it can be cached for good.
    return Response(content=data, media_type=content_type,
                    headers={"Cache-Control": "private, max-age=31536000, immutable"})


@router.get("/covers/{name}")
def cover(name: str, sig: str = ""):
    path = COVERS_DIR / name
    if (not books.image_sig_ok("cover", name, sig) or path.parent != COVERS_DIR
            or not path.is_file()):
        return Response(status_code=404)
    return FileResponse(path, headers={"Cache-Control": "private, max-age=86400"})


@router.get("/health")
def health():
    """Unauthenticated liveness check for the app's "can I reach the server" test.
    last_backup: when the Pi's nightly Drive backup last succeeded (backup.py
    writes it into state), for the app's diagnostics screen."""
    try:
        last = db.get_state("last_backup")
    except Exception:  # the database being down must not fail the liveness check
        last = None
    return {"ok": True, "last_backup": last}


# ---------- wiring ----------

FUNNEL_HEADERS = ("tailscale-funnel-request", "x-forwarded-for", "x-forwarded-host")


HOME_LAN = ipaddress.ip_network("192.168.0.0/16")


def _outside_lan(request: Request) -> bool:
    """Whether the caller is not on the home LAN (nor this machine). The test
    client's "testclient" isn't an address and counts as inside."""
    try:
        ip = ipaddress.ip_address(request.client.host if request.client else "")
    except ValueError:
        return False
    return not (ip in HOME_LAN or ip.is_loopback)


# Firmware a panel installs by itself (ESPHome's http_request update), one
# folder per panel: home/ for the first one, else its id. firmware/publish.py
# puts manifest.json and firmware.bin there.
FIRMWARE_DIR = Path(os.environ.get("FIRMWARE_DIR", "/app/firmware"))


def _firmware(name: str) -> Path:
    return FIRMWARE_DIR / (db.panel.get() or "home") / name


def _update_due(request: Request) -> bool:
    """A newer (or older: a rollback) build is waiting for this panel. Only
    firmware that says its version (fw=) knows the "update" reply, and never on
    a nearly flat battery: a flash that dies halfway needs a USB cable. Not on
    the 30-minute timer wakes either: an install is a minute of Wi-Fi, so it
    waits for a button (or a power-up), when someone is there anyway."""
    if request.query_params.get("cause") == "timer":
        return False
    fw = request.query_params.get("fw")
    try:
        latest = json.loads(_firmware("manifest.json").read_text(encoding="utf-8"))["version"]
    except (OSError, ValueError, KeyError):
        return False
    mv = request.query_params.get("battery_mv", "")
    low = mv.isdigit() and 0 < int(mv) < 3600
    return bool(fw) and latest != fw and not low


def _proxied(request: Request) -> bool:
    """Arrived through Tailscale Funnel (from the internet), unless it is a
    panel listed in FUNNEL_PANELS: a friend's panel with no relay at their home
    calls /device/ over Funnel, and its long random id works as its password."""
    if not any(h in request.headers for h in FUNNEL_HEADERS):
        return False
    return not (request.url.path.startswith("/device/")
                and request.query_params.get("panel", "") in _env_list("FUNNEL_PANELS"))


def register(app):
    """Attach the API to the web app. Called once from app.py."""

    @app.middleware("http")
    async def funnel_guard(request: Request, call_next):
        # Funnel forwards /api/v1 and /device, but if that config is ever
        # widened, the LAN-only pages (no login of their own) and the panels'
        # /device/* (bar FUNNEL_PANELS) must still not be served to the internet. Anything
        # that arrived through a proxy is treated as from outside: on the LAN,
        # browsers and the panel talk to this server directly.
        path = request.url.path
        if not path.startswith(PREFIX + "/") and _proxied(request):
            return JSONResponse({"error": "not_found"}, status_code=404)
        # A friend's panel comes in through a relay on Tailscale, which reaches
        # this container from outside the home LAN. From there only another
        # panel's own routes: never the LAN pages, nor the first panel's.
        if (not path.startswith(PREFIX + "/") and _outside_lan(request)
                and not (path.startswith("/device/") and request.query_params.get("panel"))):
            return JSONResponse({"error": "not_found"}, status_code=404)
        return await call_next(request)

    @app.middleware("http")
    async def unlinked_panel(request: Request, call_next):
        # A panel no book has claimed shows its pairing code instead of
        # anything else, on whichever screen it asks for.
        path = request.url.path
        # Registered after funnel_guard, so it runs first: never answer proxied calls.
        if not path.startswith("/device/") or _proxied(request):
            return await call_next(request)
        panel_id = request.query_params.get("panel", "")
        # Runs before funnel_guard, so its rule again: from outside the LAN
        # (a relayed friend's panel) only a named panel, never the first one.
        if (panel_id and not PANEL_ID.fullmatch(panel_id)) or (
                not panel_id and _outside_lan(request)):
            return PlainTextResponse("not found", status_code=404)
        # Everything this request does (here and in the device routes, which
        # run in a copy of this context) is for that panel's state.
        token = db.panel.set(panel_id)
        try:
            if panel_id:
                await run_in_threadpool(_register, panel_id)
            return await _device(request, call_next)
        finally:
            db.panel.reset(token)

    async def _device(request: Request, call_next):
        path = request.url.path
        cause = request.query_params.get("cause")
        # Before pairing: a panel nobody has linked yet can still update itself.
        if path == "/device/wake" and await run_in_threadpool(_update_due, request):
            return PlainTextResponse("update")
        if path in ("/device/firmware.json", "/device/firmware.bin"):
            f = _firmware("manifest.json" if path.endswith(".json") else "firmware.bin")
            if not f.is_file():
                return PlainTextResponse("not found", status_code=404)
            return FileResponse(f, media_type="application/json" if path.endswith(".json")
                                else "application/octet-stream")
        if path == "/device/wake" and cause == "pair":
            await run_in_threadpool(start_pairing)
        if not await run_in_threadpool(panel_owner):
            if path == "/device/wake":
                # A timer wake redraws only once the code on show has expired.
                live = cause == "timer" and await run_in_threadpool(_live_code)
                return PlainTextResponse("none" if live else "load.png")
            if path.endswith(".png"):
                png = await run_in_threadpool(pair_png)
                if png:
                    return Response(content=png, media_type="image/png")
        return await call_next(request)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=CORS_ORIGINS,
        allow_origin_regex=CORS_ORIGIN_REGEX,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "X-Book", "X-Lang"],
        max_age=3600,
    )

    @app.exception_handler(ApiError)
    async def api_error(request: Request, exc: ApiError):
        return JSONResponse(exc.detail, status_code=exc.status_code)

    app.add_event_handler("startup", books.init_schema)
    # Friends made before the mirror existed, and any mirror write that failed.
    app.add_event_handler("startup", lambda: threading.Thread(
        target=books.mirror_all_friends, daemon=True).start())
    app.add_event_handler("startup", lambda: threading.Thread(target=_purge_daily, daemon=True).start())
    app.include_router(router)
