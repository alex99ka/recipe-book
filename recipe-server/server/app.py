"""FastAPI app: syncs Hebrew translations from Mealie-tagged recipes, and
serves the device-facing bitmap API.

Recipe content (add/edit/import-from-URL) is managed in Mealie itself, not
here — this app's job is narrow: watch recipes tagged `MEALIE_DISPLAY_TAG`,
keep a Hebrew translation of each up to date, and hand the current one to
the e-ink device as a PNG.

Run with: uvicorn app:app --host 0.0.0.0 --port 8000
"""
import base64
import hashlib
import json
import os
import contextvars
import random
import threading
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from typing import Optional
from urllib.parse import quote

import requests
from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import (HTMLResponse, PlainTextResponse, RedirectResponse,
                               Response)
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from playwright.sync_api import Error as PlaywrightError

import ai
import alerts
import ambient
import battery
import books
from battery import battery_percent
import cookbooks
import db
import fonts
import mealie_client
import pagecache
import pricing
import render
import scaling
import stock_photos
import video

BASE_DIR = Path(__file__).parent

app = FastAPI(title="TRMNL Recipe Book")


@app.middleware("http")
async def _alert_on_failure(request: Request, call_next):
    """A route that crashes or answers 5xx tells Telegram once (alerts.py)."""
    job = alerts.route(request.method, request.url.path)
    try:
        response = await call_next(request)
    except Exception as e:
        alerts.failed(job, e)
        raise
    if response.status_code >= 500:
        alerts.failed(job, f"HTTP {response.status_code}")
    else:
        alerts.ok(job)
    return response

templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
# Serves the web app's stylesheet and the Hebrew webfonts. The same font files
# are used for rendering the panel, so there is one copy, not two.
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")

# The stylesheet URL never changes between deploys, so a browser that already
# has it cached can go on showing an old layout indefinitely after a redeploy
# — which looks exactly like "the design is broken in this browser" when it is
# really just stale. `?v=<mtime>` changes whenever app.css does, forcing a
# fresh fetch without needing every visitor to hard-refresh by hand.
_APP_CSS_PATH = BASE_DIR / "static" / "css" / "app.css"
templates.env.globals["css_version"] = lambda: int(_APP_CSS_PATH.stat().st_mtime)
# The cookbook list is fixed at deploy time (a new book needs a cover image
# added by hand anyway), so the sidebar reads it as a template global rather
# than every route threading it through its own context dict.
templates.env.globals["COOKBOOKS"] = cookbooks.COOKBOOKS

# Rendered pages, in memory in front of pagecache's copy on disk. Both are keyed
# by everything that changes the pixels, and both are cleared per-slug whenever
# that recipe gets a fresh translation — see _clear_cache.
#
# The disk layer is what makes a button press fast: rendering is a Chromium
# launch and several seconds, and holding the results only in this process meant
# every deploy, reboot and crash threw them away. The panel would then answer a
# press with "preparing…" for a recipe it had rendered many times before.
_bitmap_cache: dict[tuple, list[bytes]] = {}


def _clear_cache(slug: str):
    for key in [k for k in _bitmap_cache if k[0] == slug]:
        del _bitmap_cache[key]
    pagecache.clear(slug)


def _all_recipes() -> list[dict]:
    """Mealie's recipes without those deleted in the app, which stay there until
    their undo runs out."""
    hidden = books.trashed_recipe_ids()
    return [r for r in mealie_client.list_all_recipes() if r.get("id") not in hidden]


@app.on_event("startup")
def startup():
    db.init_db()
    threading.Thread(target=_prerender_all, daemon=True).start()


def _prerender_all():
    """Render every recipe that is not already on disk, once, in the background.

    The user's ask was to keep a ready image of everything they have interacted
    with. Rendering the whole book instead is barely more work — it is a few
    minutes the first time and nothing on every start after, because the results
    are durable — and it means no recipe is ever the slow one. A press is then a
    disk read regardless of what is selected.

    Deliberately serial: this shares the Pi with Mealie, Home Assistant and
    Pi-hole, and a burst of parallel Chromiums to save four minutes of
    unattended background work would be a poor trade.
    """
    try:
        slug = db.get_state("selected_slug")
        if slug:
            _warm(slug)      # whatever is on the panel comes first
    except Exception:
        pass                 # never let cache warming stop the server starting

    try:
        recipes = _all_recipes()
    except Exception:
        return
    style, mult = _style(), _recipe_scale()
    done = 0
    for r in recipes:
        if pagecache.has(r["slug"], False, style["font"], style["scale"], mult):
            continue
        try:
            _get_device_pages(r["slug"], False)
            done += 1
        except Exception:
            continue         # one bad recipe must not stop the rest
    if done:
        print(f"pre-rendered {done} recipe(s); cache now {pagecache.stats()}", flush=True)


def _ensure_translated(slug: str) -> dict:
    """Fetch a recipe from Mealie and (re)translate it if what is translated
    (name, ingredients, steps, servings, time) changed since the last time.
    Returns the cached translation row.

    The row is stamped with a fingerprint of that content, not Mealie's
    updatedAt: tags, a photo or a source link move updatedAt too, and must not
    cost a Claude call. Rows from before the fingerprint carry updatedAt; one
    that still matches is current and gets the fingerprint instead."""
    mealie_recipe = mealie_client.get_recipe(slug)
    updated_at = mealie_recipe.get("updatedAt") or mealie_recipe.get("dateUpdated")
    ingredients = mealie_client.ingredient_lines(mealie_recipe)
    steps = mealie_client.instruction_lines(mealie_recipe)
    servings = str(mealie_recipe.get("recipeServings") or "")
    time_minutes = str(mealie_recipe.get("totalTime") or mealie_recipe.get("prepTime") or "")
    stamp = "content:" + hashlib.sha256(json.dumps(
        [mealie_recipe["name"], ingredients, steps, servings, time_minutes],
        ensure_ascii=False).encode()).hexdigest()[:32]
    cached = db.get_translation(slug)
    if cached and cached["source_updated_at"] in (stamp, updated_at):
        if cached["source_updated_at"] != stamp:
            db.restamp_translation(slug, stamp)
        return cached

    translation = ai.translate_to_hebrew(
        mealie_recipe["name"], ingredients, steps, servings, time_minutes
    )

    # Store the Hebrew forms rather than Mealie's raw values: Mealie gives
    # servings as "4.0" and the time as English free text ("1 hour 5 minutes"),
    # both of which looked out of place beside Hebrew body text on the panel.
    # Fall back to the raw value if the model returned an empty string.
    db.upsert_translation(
        slug,
        translation.title_he,
        "\n".join(translation.ingredients_he),
        "\n".join(translation.steps_he),
        translation.servings_he or servings,
        translation.time_he or time_minutes,
        stamp,
    )
    _clear_cache(slug)
    # Same trigger as the Hebrew: new recipe or changed lines.
    _estimate_nutrition(slug, translation.ingredients_he, translation.servings_he or servings)
    return db.get_translation(slug)


def _estimate_nutrition(slug: str, ingredients: list[str], servings: str) -> bool:
    """Per-serving nutrition into Mealie. Never fails the caller: the recipe
    is fine without it, and the backfill script fills gaps later."""
    if not ingredients:
        return False
    try:
        mealie_client.set_nutrition(slug, ai.nutrition(ingredients, servings).model_dump())
        return True
    except Exception as e:
        print(f"nutrition failed for {slug}: {e}")
        return False


_warming: set[str] = set()
_warm_lock = threading.Lock()


def _warm(slug: str):
    """Translate and render a recipe ahead of the device asking for it.

    The device's HTTP timeout is 15s, but a first-time translation plus render
    takes a minute or more. Doing that work inside the device's request meant it
    always timed out and the panel silently kept its old image, no matter how
    many times the button was pressed. So the work happens when the recipe is
    chosen in the UI instead — by the time anyone presses the button, the PNG is
    already cached and served in milliseconds.
    """
    with _warm_lock:
        if slug in _warming:
            return
        _warming.add(slug)
    try:
        _get_device_pages(slug, False)
    except Exception:
        # Deliberately swallowed: this runs detached from any request, and a
        # failure here must not take the server down. The UI reports the recipe
        # as still preparing, and the next attempt retries.
        pass
    finally:
        with _warm_lock:
            _warming.discard(slug)


def _has_translation(slug: str) -> bool:
    """Whether the Hebrew for this recipe is already stored.

    Translations are permanent, keyed by Mealie's own updatedAt — a recipe is
    only ever re-translated if its content actually changes in Mealie.
    """
    try:
        return db.get_translation(slug) is not None
    except Exception:
        return False


def _is_ready(slug: str) -> bool:
    return _cached(slug, False)


# What the app's screen settings can change, each with its allowed values;
# the first is the default (the panel as it always looked).
DISPLAY = {
    "layout": ("columns", "stacked"),        # ingredients beside the steps, or above them
    "spacing": ("normal", "compact", "airy"),
    "meta": ("on", "off"),                   # the servings and time line
    "numbers": ("on", "off"),                # numbered steps, or bullets
    "idle_after": ("90", "30", "60", "120", "180", "never"),  # minutes untouched before the rest screen
    "days": ("5", "1", "2", "3", "4", "6", "7"),              # calendar days on the rest screen
    "weather": ("on", "off"),
    "battery": ("on", "off"),
}
LINE_HEIGHT = {"compact": 1.3, "normal": 1.5, "airy": 1.75}


def _display() -> dict:
    """This panel's screen settings, every key filled in."""
    try:
        saved = json.loads(db.get_state("panel_display") or "{}")
    except ValueError:
        saved = {}
    # Until someone picks, the .env values the panel always used.
    env = {"idle_after": str(IDLE_AFTER_MINUTES), "days": str(IDLE_CALENDAR_DAYS)}
    return {k: saved[k] if saved.get(k) in v else env.get(k, v[0]) for k, v in DISPLAY.items()}


def _style() -> dict:
    """Current display style (font family and size) from saved settings."""
    s = db.get_states(["font_family", "font_scale"])
    return {"font": s["font_family"] or fonts.DEFAULT_FONT,
            "scale": s["font_scale"] or fonts.DEFAULT_SCALE,
            "display": _display()}


def _clamp_scale(value) -> float:
    """x1/2 to x50 in halves; a whole number stays an int, so its cache key is "2", not "2.0"."""
    v = max(0.5, min(50.0, round(float(value or 1) * 2) / 2))
    return int(v) if v == int(v) else v


def _recipe_scale() -> float:
    """How many times the displayed recipe is multiplied (1 = as written, 0.5 = half)."""
    try:
        return _clamp_scale(db.get_state("recipe_scale"))
    except (TypeError, ValueError):
        return 1


def _thread(target, args=(), daemon=True) -> threading.Thread:
    """A thread that renders for the same panel as the request that started it."""
    return threading.Thread(target=contextvars.copy_context().run, args=(target, *args),
                            daemon=daemon)


def _get_device_pages(slug: str, low_battery: bool) -> list[bytes]:
    """All screens for a recipe, rendered once and cached.

    Rendering spawns Chromium and takes seconds, so pages are built as a set the
    first time a recipe is shown; paging through it afterwards is just a list
    index and stays instant on battery.

    The cache key includes the style, so changing font or size produces a
    separate set rather than serving stale pages — and switching back to a
    previous style is instant because its pages are still cached.
    """
    style = _style()
    mult = _recipe_scale()
    key = (slug, low_battery, style["font"], style["scale"], mult)
    if key in _bitmap_cache:
        return _bitmap_cache[key]

    on_disk = pagecache.load(slug, low_battery, style["font"], style["scale"], mult)
    if on_disk:
        _bitmap_cache[key] = on_disk
        return on_disk

    translation = _ensure_translated(slug)
    try:
        pages = render.render_recipe_device_pages(
            translation, low_battery=low_battery, style=style, scale=mult)
    except Exception as e:
        alerts.failed("panel render", f"{slug}: {e}")
        raise
    alerts.ok("panel render")
    _bitmap_cache[key] = pages
    pagecache.store(slug, low_battery, style["font"], style["scale"], mult, pages)
    return pages


def _cached(slug: str, low_battery: bool) -> bool:
    """Whether this recipe can be served without rendering anything.

    Checks the disk as well as this process's memory, so a restart does not make
    every recipe look unprepared — reading three PNGs off the Pi's disk is about
    a millisecond, comfortably inside the device's budget.
    """
    style = _style()
    key = (slug, low_battery, style["font"], style["scale"], _recipe_scale())
    return key in _bitmap_cache or pagecache.has(
        slug, low_battery, style["font"], style["scale"], _recipe_scale())


def _record_battery(mv: int):
    """Store a battery reading, noting a charge when the voltage jumped."""
    state = db.get_states(["last_battery_mv", "charged_at", "ref_at", "ref_pct"])
    db.set_states(battery.update(state, mv, datetime.now(timezone.utc)))


# Error screens, cached so a failure never costs a render on the device's clock.
_error_cache: dict = {}


def _error_png(kind: str) -> Optional[bytes]:
    """Render (and cache) the screen for a given failure.

    Returning 204 on failure was the original sin: the panel kept its previous
    image, so every fault looked identical from the kitchen. Showing the reason
    costs one render and saves an evening of guessing.
    """
    key = (kind, db.panel.get())                 # drawn in that panel's font
    if key in _error_cache:
        return _error_cache[key]
    screens = {
        "no_recipes": (
            "אין מתכונים",
            "עדיין לא נוספו מתכונים לספר.",
            "כדי להוסיף: פתחי את ספר המתכונים בטלפון והוסיפי מתכון.",
        ),
        # Two different waits, and they are not the same length. Saying
        # "translating, about a minute" for both was simply wrong once every
        # recipe in the book had its Hebrew stored: the panel was announcing a
        # translation that had happened weeks earlier, for what is really a few
        # seconds of page layout.
        "preparing": (
            "מכינה את התצוגה",
            "מסדרת את המתכון לעמודים בשביל המסך.",
            "עוד כמה שניות — לחצי שוב על הכפתור.",
        ),
        "translating": (
            "מתרגמת לעברית",
            "זה מתכון חדש, ואני מתרגמת אותו לעברית.",
            "זה קורה פעם אחת בלבד לכל מתכון ולוקח כדקה. לחצי שוב בעוד רגע.",
        ),
        # There is deliberately no "cannot reach the server" screen, here or on
        # the device. This server obviously cannot draw one while it is the
        # thing that is unreachable, and the device's local copy was removed at
        # the user's request: e-ink holds its picture without power, so a failed
        # fetch leaves the screensaver or recipe in place, which is more useful
        # than an error and does not need dismissing.
    }
    if kind not in screens:
        return None
    title, detail, fix = screens[kind]
    try:
        png = render.render_error_png(title, detail, fix, style=_style())
    except Exception:
        return None
    _error_cache[key] = png
    return png


def _error_response(kind: str) -> Response:
    png = _error_png(kind)
    if not png:
        return Response(status_code=204)
    return Response(content=png, media_type="image/png")


def _selected_slug() -> Optional[str]:
    """The recipe chosen in the web UI, falling back to the most recent one so
    the panel still shows something if nothing has been picked yet.

    The fallback is persisted rather than just returned, so the picker can mark
    which recipe is actually on the screen — otherwise the panel shows a recipe
    that the UI displays as unselected.
    """
    slug = db.get_state("selected_slug")
    if slug:
        return slug
    recipes = _all_recipes()
    if not recipes:
        return None
    slug = recipes[0]["slug"]
    db.set_state("selected_slug", slug)
    return slug


# ---------- Status page (sync visibility, not recipe CRUD — that's Mealie's job) ----------

@app.get("/", response_class=HTMLResponse)
def gallery(request: Request, q: str = "", msg: str = "", err: str = "",
            owner: str = "", tag: str = "", stars: str = ""):
    """The picker: every recipe, with one button to put it on the screen.

    Filtering matters once a cookbook import puts dozens of recipes in here —
    a plain list stops being navigable somewhere around twenty.
    """
    error = err or None
    recipes = []
    try:
        # Fetched unfiltered and searched here rather than passing `q` to Mealie:
        # Mealie searches names only, so a search for "טבעוני" would miss every
        # recipe that carries it as a tag. With a library this size the whole
        # list is cheap to scan.
        items = _all_recipes()
    except requests.RequestException as e:
        items = []
        error = f"לא ניתן להתחבר ל-Mealie: {e}"
    # Use the same resolution the device does, so the badge reflects what is
    # actually on the panel rather than only what was explicitly picked.
    selected = _selected_slug() if items else None
    translations = {t["mealie_slug"]: t for t in db.list_translations()} if items else {}
    ratings = db.get_ratings() if items else {}
    min_stars = parse_stars(stars)
    all_tags, all_owners, all_cats, all_books = set(), set(), set(), set()
    for r in items:
        cached = translations.get(r["slug"])
        r_owner, tags = mealie_client.split_owner(mealie_client.names_of(r, "tags"))
        cats = mealie_client.names_of(r, "recipeCategory")
        if r_owner:
            all_owners.add(r_owner)
        all_tags.update(tags)
        all_cats.update(cats)
        all_books.update(t for t in tags if t in SOURCE_BOOKS)
        # Filters are applied here rather than in the Mealie query so the chip
        # lists still show every option, not just those matching the current
        # filter — otherwise picking one filter hides the way back out.
        if owner and r_owner != owner:
            continue
        if tag and tag not in tags and tag not in cats:
            continue
        # An unrated recipe never passes a star filter: "4 and up" means rated 4 and up.
        if min_stars and ratings.get(r["id"], 0) < min_stars:
            continue
        if q:
            haystack = " ".join(
                [r["name"], cached["title_he"] if cached else ""] + tags + cats
            ).lower()
            if q.strip().lower() not in haystack:
                continue
        # Split off the source-book tag so it renders as its own chip rather
        # than sitting indistinguishable among arbitrary tags on the card.
        r_book, plain_tags = mealie_client.split_source_book(tags, SOURCE_BOOKS)
        recipes.append({
            "slug": r["slug"],
            "name": r["name"],
            "title_he": cached["title_he"] if cached else None,
            "image": mealie_client.image_url(r),
            "is_selected": r["slug"] == selected,
            "rating": ratings.get(r["id"]),
            "owner": r_owner,
            "source_book": r_book,
            "tags": plain_tags[:4],
            "categories": cats[:2],
        })

    # The spotlight always reflects what is actually on the panel, independent
    # of any active search/filter — otherwise filtering the grid could hide the
    # one recipe the page most wants to show.
    spotlight = None
    if selected:
        for r in items:
            if r["slug"] != selected:
                continue
            cached = translations.get(r["slug"])
            r_owner, _ = mealie_client.split_owner(mealie_client.names_of(r, "tags"))
            spotlight = {
                "slug": r["slug"],
                "name": r["name"],
                "title_he": cached["title_he"] if cached else None,
                "image": mealie_client.image_url(r),
                "owner": r_owner,
                "categories": mealie_client.names_of(r, "recipeCategory")[:2],
            }
            break

    return templates.TemplateResponse(
        "gallery.html",
        {"request": request, "recipes": recipes, "error": error, "msg": msg or None,
         "q": q, "spotlight": spotlight,
         "pending": _panel_pending() and (not selected or _is_ready(selected)),
         "preparing": bool(selected) and not _is_ready(selected),
         # Distinguishes the two waits, which take very different times and
         # deserve different messages: translating a recipe for the first time
         # is a ~60-90s Claude call, while re-laying-out an already-translated
         # one is ~5s of local rendering. Saying "translating" for both was
         # simply wrong — translations are cached permanently.
         "translating": bool(selected) and not _has_translation(selected),
         "battery": battery_percent(db.get_state("last_battery_mv")),
         "owner": owner, "tag": tag, "stars": min_stars,
         "all_owners": sorted(all_owners),
         # `trmnl` is a leftover from when the display required a tag; it means
         # nothing now and would just take up a filter slot.
         "all_tags": sorted(t for t in all_tags
                            if t != mealie_client.DISPLAY_TAG),
         "tag_groups": _tag_groups(all_tags, all_cats, all_books),
         "total": len(items)},
    )


@app.get("/cookbook/{slug}", response_class=HTMLResponse)
def cookbook_detail(request: Request, slug: str):
    """A single cookbook, cover to table of contents: every recipe it
    contributed, grouped by category and kept in the book's own order.

    Anything not tagged with a known cookbook (a video import, a URL scrape,
    a hand-typed recipe) belongs to the virtual "מתכונים מהאינטרנט" book
    instead of being left off the shelf entirely.
    """
    book = cookbooks.BY_SLUG.get(slug)
    if not book:
        return RedirectResponse("/", status_code=303)
    try:
        items = _all_recipes()
    except requests.RequestException as e:
        return templates.TemplateResponse("cookbook.html", {
            "request": request, "book": book, "sections": [], "total": 0,
            "error": f"לא ניתן להתחבר ל-Mealie: {e}",
        })

    selected = _selected_slug()
    translations = {t["mealie_slug"]: t for t in db.list_translations()}
    ratings = db.get_ratings()

    matched = []
    for r in items:
        r_owner, tags = mealie_client.split_owner(mealie_client.names_of(r, "tags"))
        r_book, plain_tags = mealie_client.split_source_book(tags, cookbooks.TAGS)
        belongs = (r_book == book["tag"]) if book["tag"] else (r_book is None)
        if belongs:
            matched.append((r, r_owner, plain_tags))

    # createdAt ascending approximates the book's own page order: every
    # import path (do_import.py, import_cookbooks.py) creates recipes in the
    # order it reads them from the PDF, so insertion order tracks page order
    # even though Mealie has no page-number field of its own to sort by.
    matched.sort(key=lambda t: t[0].get("createdAt") or "")

    # Grouped by first category, preserving each category's first-appearance
    # position — which, given the sort above, reconstructs the book's own
    # section order (breakfasts before mains before desserts, ...) for free.
    sections: list[dict] = []
    by_name: dict[str, dict] = {}
    for r, r_owner, plain_tags in matched:
        cached = translations.get(r["slug"])
        cats = mealie_client.names_of(r, "recipeCategory")
        cat_name = cats[0] if cats else "ללא קטגוריה"
        section = by_name.get(cat_name)
        if section is None:
            section = {"name": cat_name, "anchor": f"cat-{len(sections)}", "recipes": []}
            by_name[cat_name] = section
            sections.append(section)
        section["recipes"].append({
            "slug": r["slug"],
            "name": r["name"],
            "title_he": cached["title_he"] if cached else None,
            "image": mealie_client.image_url(r),
            "is_selected": r["slug"] == selected,
            "rating": ratings.get(r["id"]),
            "owner": r_owner,
            # Every card on this page already belongs to `book` — repeating
            # it as a chip on all of them would just be noise.
            "source_book": None,
            "tags": plain_tags[:4],
            "categories": cats[:2],
        })

    return templates.TemplateResponse("cookbook.html", {
        "request": request, "book": book, "sections": sections,
        "total": len(matched), "error": None,
    })


def _battery_view() -> dict:
    """Battery panel for the settings page: last charge and time left, in local time."""
    e = battery.estimate(db.get_states(
        ["last_battery_mv", "last_seen_at", "charged_at", "ref_at", "ref_pct"]))
    tz = render._local_now().tzinfo
    now = datetime.now(timezone.utc)
    for k in ("charged_at", "empty_at"):
        if e[k]:
            e[k] = e[k].astimezone(tz)
    e["charged_days_ago"] = (now - e["charged_at"]).days if e["charged_at"] else None
    if e["empty_at"]:
        # Measured to the last reading; count down from now.
        e["days_left"] = max(0.0, (e["empty_at"] - now).total_seconds() / 86400)
    return e


@app.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request, msg: str = "", err: str = ""):
    """Device management: display style, idle screen, calendars, OTA window.

    Split out of the gallery so the home page stays a pure recipe browser —
    these controls are about the physical panel, not about finding something
    to cook.
    """
    return templates.TemplateResponse(
        "settings.html",
        {"request": request, "msg": msg or None, "error": err or None,
         "battery": battery_percent(db.get_state("last_battery_mv")),
         "batt": _battery_view(),
         "idle_queued": db.get_state("force_idle") == "1",
         "fonts": fonts.FONTS, "scales": fonts.SCALES,
         # Shown in the settings page so "why was that one slow?" has an answer
         # on screen rather than needing the server logs.
         "cache": pagecache.stats(),
         "ota_armed": _ota_armed(),
         "font_now": _style()["font"], "scale_now": _style()["scale"]},
    )


# Source-book tags, so the dropdown (and the /cookbook pages) can group them
# apart from ordinary tags. cookbooks.py is the canonical registry now.
SOURCE_BOOKS = cookbooks.TAGS


def _tag_groups(tags: set, cats: set, books: set) -> list:
    """Tags grouped for the dropdown.

    A flat alphabetical list of 40+ tags is hard to scan; separating the course,
    the cookbook a recipe came from, and everything else makes the common
    choices findable.
    """
    plain = sorted(t for t in tags
                   if t not in books and t != mealie_client.DISPLAY_TAG)
    return [
        ("קטגוריה", sorted(cats)),
        ("ספר מקור", sorted(books)),
        ("תגיות", plain),
    ]


def _panel_pending() -> bool:
    """True when a recipe has been chosen but the panel hasn't fetched since.

    The device sleeps between button presses, so a selection is queued rather
    than applied — surfacing that is the difference between "press the button"
    and "it's broken".
    """
    selected_at = db.get_state("selected_at")
    if not selected_at:
        return False
    last_seen = db.get_state("last_seen_at")
    if not last_seen:
        return True
    return last_seen < selected_at


@app.post("/select/{slug}")
def select_recipe(slug: str, scale: str = Form("1")):
    """Put a recipe on the panel. Resets to its first page so the next button
    press shows the start of the recipe, not wherever the last one left off."""
    try:
        mult = _clamp_scale(scale)
    except ValueError:
        mult = 1
    # Stored before _select so the warm-up renders at the right multiplier
    # rather than rendering once at x1 and again on the next request.
    db.set_states({"recipe_scale": mult})
    _select(slug)
    note = 'המתכון נבחר! לחצי על הכפתור במסך כדי להציג אותו'
    if mult != 1:
        note = f'המתכון נבחר בכמות ×{scaling.factor_label(mult)}! לחצי על הכפתור במסך כדי להציג אותו'
    return RedirectResponse(f"/?msg={quote(note)}", status_code=303)


def _select(slug: str):
    """Make `slug` the displayed recipe, starting from its first page.

    page_slug is deliberately cleared rather than set to `slug`: device_next
    advances a page only when it is still serving the same recipe it served
    last time, so setting it here made the first press after choosing a recipe
    skip straight to page 2.
    """
    db.set_state("selected_slug", slug)
    db.set_state("page_slug", "")
    db.set_state("page_index", 0)
    # Recorded so the picker can tell whether the panel has caught up yet: the
    # device is asleep and unreachable between presses, so a selection sits
    # pending until someone presses the button. Without this the UI looks like
    # nothing happened.
    db.set_state("selected_at", datetime.now(timezone.utc).isoformat())
    # Wait briefly for the render: an already-translated recipe re-renders in
    # ~4-6s, and waiting closes the window where a button press finds an empty
    # cache and silently does nothing. A recipe that still needs translating
    # blows past the timeout and falls back to the "preparing" banner.
    _t = _thread(_warm, args=(slug,), daemon=True)
    _t.start()
    _t.join(timeout=12)


@app.get("/add", response_class=HTMLResponse)
def add_form(request: Request, err: str = ""):
    return templates.TemplateResponse("add.html", {"request": request, "error": err or None})


@app.post("/add")
async def add_recipe(
    url: str = Form(""),
    text: str = Form(""),
    owner_choice: str = Form(""),
    pdf: Optional[UploadFile] = File(None),
    source_photo: Optional[UploadFile] = File(None),
    photo: Optional[UploadFile] = File(None),
):
    """One entry point for all input styles: a link, pasted text, a PDF, or a
    photo of a recipe (handwritten or printed).

    A URL goes through Mealie's own scraper (it handles the common recipe sites
    well). Everything else goes through Claude to become a structured recipe,
    since none of it has reliable structure to parse mechanically.
    """
    raw = text
    try:
        if url.strip() and video.is_video_url(url.strip()):
            # A cooking video is not a web page with recipe metadata, so the
            # normal scraper has nothing to find. The caption usually holds the
            # ingredients; subtitles and, failing that, the audio fill the rest.
            raw, meta = video.gather_text(url.strip())
            if len(raw) < video.MIN_USEFUL_CHARS:
                return RedirectResponse(
                    f"/add?err={quote('לא הצלחתי לחלץ מספיק טקסט מהסרטון. נסי להעתיק את תיאור הסרטון ולהדביק אותו בשדה הטקסט.')}",
                    status_code=303)
            slug = _create_from_text(raw)
            if not slug:
                return RedirectResponse(
                    f"/add?err={quote('לא זיהיתי מתכון בסרטון הזה.')}", status_code=303)
            # Keep the link so the video stays one tap from the written version.
            try:
                mealie_client.set_source_url(slug, meta["url"])
            except requests.RequestException:
                pass
            # Before the background stock-photo search, which then skips it.
            video.attach_thumbnail(slug, meta)
        elif url.strip():
            try:
                slug = mealie_client.create_from_url(url.strip())
            except requests.RequestException:
                # Mealie's scraper only handles pages carrying recipe metadata,
                # and plenty of sites either omit it, render via JavaScript, or
                # block scrapers outright. Rather than dead-ending the user,
                # load the page in a real browser and let Claude read it — the
                # same path pasted text takes.
                raw = render.fetch_page_text(url.strip())
                slug = _create_from_text(raw)
                if not slug:
                    return RedirectResponse(
                        f"/add?err={quote('לא הצלחתי לקרוא מתכון מהקישור הזה. נסי להעתיק את הטקסט של המתכון ולהדביק אותו בשדה הטקסט.')}",
                        status_code=303)
        elif source_photo is not None and source_photo.filename:
            slug = _create_from_image(await source_photo.read(),
                                      source_photo.content_type or "image/jpeg")
            if not slug:
                return RedirectResponse(
                    f"/add?err={quote('לא הצלחתי לזהות מתכון בתמונה')}", status_code=303)
        else:
            if pdf is not None and pdf.filename:
                data = await pdf.read()
                raw = _pdf_text(data)
            if not raw.strip():
                return RedirectResponse(
                    f"/add?err={quote('לא הוזן מתכון. הדביקי טקסט, קישור, קובץ PDF או תמונה')}",
                    status_code=303)
            slug = _create_from_text(raw)
            if not slug:
                return RedirectResponse(
                    f"/add?err={quote('לא הצלחתי לזהות מתכון בטקסט שהודבק')}", status_code=303)
    except PlaywrightError:
        return RedirectResponse(
            f"/add?err={quote('לא הצלחתי לפתוח את הקישור. בדקי שהכתובת נכונה, או הדביקי את הטקסט של המתכון.')}",
            status_code=303)
    except RuntimeError:
        # yt-dlp failing (blocked, geo-restricted, YouTube's bot-check) is a
        # video-fetch failure like any other — same friendly message as a
        # video with too little text, not a 500.
        return RedirectResponse(
            f"/add?err={quote('לא הצלחתי לחלץ מספיק טקסט מהסרטון. נסי להעתיק את תיאור הסרטון ולהדביק אותו בשדה הטקסט.')}",
            status_code=303)
    except requests.RequestException as e:
        return RedirectResponse(f"/add?err={quote(f'שגיאה בשמירת המתכון: {e}')}", status_code=303)

    # A manually-attached photo wins outright — it is a deliberate choice, so
    # the automatic Pexels search never gets a chance to run over it.
    if photo is not None and photo.filename:
        try:
            mealie_client.set_recipe_image(slug, await photo.read(), photo.filename)
        except requests.RequestException:
            pass  # the recipe itself is already saved; a failed photo isn't worth failing the add over
    else:
        threading.Thread(target=_ensure_photo, args=(slug,), daemon=True).start()

    # Suggest a category and tags in the background: it costs an API call and a
    # few seconds, and the user should not wait on labels they can edit anyway.
    threading.Thread(target=_autotag, args=(slug, owner_choice), daemon=True).start()

    # Select it straight away — adding a recipe almost always means wanting it.
    _select(slug)
    return RedirectResponse(
        f"/?msg={quote('המתכון נוסף ונבחר! לחצי על הכפתור במסך כדי להציג אותו')}",
        status_code=303)


def _queue_idle():
    db.set_states({"force_idle": "1"})
    _thread(_idle_png, daemon=True).start()  # pre-render it


@app.post("/settings/idle")
def show_idle():
    """Put the idle screen up on the next button press.

    The panel cannot be pushed to — it is asleep with WiFi off — so this queues
    the request rather than applying it immediately, the same way choosing a
    recipe does.
    """
    _queue_idle()
    return RedirectResponse(
        f"/settings?msg={quote('מסך המנוחה יוצג בלחיצה הבאה על הכפתור')}", status_code=303)


def _calendars() -> list[dict]:
    """The configured calendar feeds, with a shade index each.

    Stored in the database rather than the environment so they can be added and
    removed from the web app without an ssh session and a container restart —
    which is how the wrong calendar stayed wired up for as long as it did.
    CALENDAR_ICS_URL is still honoured as a seed for an existing deployment.
    """
    raw = db.get_state("calendars")
    items = None
    if raw:
        try:
            items = json.loads(raw)
        except ValueError:
            items = None
    if items is None:
        items = ambient.env_calendars()
    usable = [c for c in items if c.get("url")]
    return [{"name": c.get("name") or f"יומן {i + 1}",
             "url": c["url"],
             "shade": ambient.shade_for(i, len(usable))}
            for i, c in enumerate(usable)]


def _save_calendars(items: list[dict]):
    db.set_state("calendars", json.dumps(
        [{"name": c["name"], "url": c["url"]} for c in items], ensure_ascii=False))
    _idle_cache.pop(db.panel.get(), None)   # the screensaver is now stale


# One line under the rest screen's header (two at most), so a quote is capped.
MAX_QUOTE_CHARS = 100


def _quotes() -> list[str]:
    """The quotes the rest screen picks from, entered in the app."""
    try:
        items = json.loads(db.get_state("quotes") or "[]")
    except ValueError:
        items = []
    return [q for q in items if isinstance(q, str) and q]


def _save_quotes(items: list[str]):
    db.set_state("quotes", json.dumps(items, ensure_ascii=False))
    _idle_cache.pop(db.panel.get(), None)


def _quote(new: bool = False) -> str:
    """Today's quote: one picked at random each day, or a fresh one on demand
    (`new`). Kept by text, so editing the list doesn't swap it silently unless
    it was the one removed. Never the same one twice in a row if there is another."""
    items = _quotes()
    if not items:
        return ""
    today = render._local_now().date().isoformat()
    try:
        pick = json.loads(db.get_state("quote_pick") or "{}")
    except ValueError:
        pick = {}
    if not new and pick.get("date") == today and pick.get("text") in items:
        return pick["text"]
    text = random.choice([q for q in items if q != pick.get("text")] or items)
    db.set_state("quote_pick", json.dumps({"date": today, "text": text}, ensure_ascii=False))
    return text


@app.get("/settings/calendars", response_class=HTMLResponse)
def calendars_page(request: Request, msg: str = "", err: str = ""):
    cals = _calendars()
    # Report what each feed actually contains, not merely that it is reachable.
    for c in cals:
        try:
            c["upcoming"] = ambient.count_upcoming(c["url"])
        except Exception as e:
            c["upcoming"] = None
            c["error"] = str(e)[:120]
    return templates.TemplateResponse(
        "calendars.html",
        {"request": request, "calendars": cals, "msg": msg or None, "error": err or None,
         "max_shades": ambient.MAX_SHADES},
    )


@app.post("/settings/calendars/add")
def calendar_add(url: str = Form(""), name: str = Form("")):
    """Add a feed, after checking it is one — a bad URL fails here, not silently
    on the panel six hours later."""
    url = url.strip()
    if not url.startswith("http"):
        return RedirectResponse(
            "/settings/calendars?err=" + quote("צריך כתובת ICS מלאה שמתחילה ב-http"),
            status_code=303)
    try:
        upcoming = ambient.count_upcoming(url)
    except Exception as e:
        return RedirectResponse(
            "/settings/calendars?err=" + quote(f"לא הצלחתי לקרוא את היומן: {e}"[:160]),
            status_code=303)
    cals = _calendars()
    if any(c["url"] == url for c in cals):
        return RedirectResponse(
            "/settings/calendars?err=" + quote("היומן הזה כבר מוגדר"), status_code=303)
    cals.append({"name": name.strip() or ambient.calendar_name(url), "url": url})
    _save_calendars(cals)
    return RedirectResponse(
        "/settings/calendars?msg=" + quote(
            f"היומן נוסף — {upcoming} אירועים בחודש הקרוב"), status_code=303)


@app.post("/settings/calendars/delete")
def calendar_delete(index: int = Form(-1)):
    cals = _calendars()
    if 0 <= index < len(cals):
        removed = cals.pop(index)
        _save_calendars(cals)
        return RedirectResponse(
            "/settings/calendars?msg=" + quote(f"היומן \"{removed['name']}\" הוסר"),
            status_code=303)
    return RedirectResponse("/settings/calendars", status_code=303)


@app.post("/settings/calendars/rename")
def calendar_rename(index: int = Form(-1), name: str = Form("")):
    cals = _calendars()
    if 0 <= index < len(cals) and name.strip():
        cals[index]["name"] = name.strip()
        _save_calendars(cals)
    return RedirectResponse("/settings/calendars", status_code=303)


@app.post("/settings/style")
def set_style(font: str = Form(""), scale: str = Form("")):
    """Change the display font or size.

    Stacks with everything else by design: style is stored as state and applied
    when pages are rendered, so choosing a recipe and bumping the size both take
    effect on the next button press rather than fighting each other.
    """
    _apply_style(font, scale)
    return RedirectResponse(f"/settings?msg={quote('התצוגה עודכנה — לחצי על הכפתור במסך')}",
                            status_code=303)


def _apply_style(font: str = "", scale: str = "", display: Optional[dict] = None):
    """Shared by the settings page and the app's PATCH /panel. [display]: only
    the keys that change, already checked against DISPLAY."""
    updates = {}
    if font and font in fonts.FONTS:
        updates["font_family"] = font
    if scale and scale in fonts.SCALES:
        updates["font_scale"] = scale
    if display:
        updates["panel_display"] = json.dumps({**_display(), **display})
        _idle_cache.pop(db.panel.get(), None)   # the rest screen changes too
    if updates:
        db.set_states(updates)
        slug = db.get_state("selected_slug")
        if slug:
            # Different style, different pagination — the whole page set has to
            # be rebuilt, and starting mid-way through a re-flowed recipe would
            # land on the wrong content.
            db.set_states({"page_index": 0, "page_slug": ""})
            # Wait for the re-render rather than backgrounding it. Re-rendering
            # an already-translated recipe takes ~4-6s, and returning
            # immediately meant a button pressed in those few seconds hit an
            # empty cache, got 204, and changed nothing — which reads exactly
            # like the setting being broken. The timeout is the escape hatch for
            # the rare case where the recipe still needs translating (~90s).
            t = _thread(_warm, args=(slug,), daemon=True)
            t.start()
            t.join(timeout=25)


def _shown_ingredients(r: dict, tr) -> list[str]:
    """The ingredient lines the recipe page shows — the Hebrew once there is
    one. Prices are entered against exactly these lines."""
    if tr:
        return [x for x in (tr["ingredients_he"] or "").splitlines() if x.strip()]
    return mealie_client.ingredient_lines(r)


@app.get("/recipe/{slug}", response_class=HTMLResponse)
def recipe_detail(request: Request, slug: str):
    """Read a recipe in the app.

    Until now a card could only be pushed to the panel or edited — there was no
    way to actually read a recipe on a phone, which is what you want at the
    shops or when the panel is showing something else. Prefers the stored Hebrew
    and falls back to Mealie's original when a recipe has not been translated
    yet, so every recipe is readable rather than only the ones shown on the
    panel.
    """
    try:
        r = mealie_client.get_recipe(slug)
    except requests.RequestException as e:
        return RedirectResponse(f"/?err={quote(str(e))}", status_code=303)

    # Opening a recipe is the best warning anyone gives that it may be headed
    # for the panel next. If its pages are not cached yet, start rendering them
    # now rather than when the button is pressed.
    if not _cached(slug, False):
        _thread(_warm, args=(slug,), daemon=True).start()
    if not r.get("image"):
        threading.Thread(target=_ensure_photo, args=(slug,), daemon=True).start()

    tr = db.get_translation(slug)
    owner, tags = mealie_client.split_owner(mealie_client.names_of(r, "tags"))
    # Split off the source-book tag so the page can show "מתוך הספר: X"
    # distinctly instead of it sitting unremarkably among ordinary tags.
    source_book, tags = mealie_client.split_source_book(tags, SOURCE_BOOKS)
    ingredients = _shown_ingredients(r, tr)
    if tr:
        title = tr["title_he"]
        steps = [x for x in (tr["steps_he"] or "").splitlines() if x.strip()]
        servings, total_time = tr["servings"], tr["time_minutes"]
    else:
        title = r.get("name", "")
        steps = mealie_client.instruction_lines(r)
        servings = str(r.get("recipeServings") or "")
        total_time = str(r.get("totalTime") or "")
    prices = pricing.match(ingredients, db.get_prices(r["id"]))

    return templates.TemplateResponse("recipe.html", {
        "request": request, "slug": slug, "title": title,
        "original": r.get("name", ""), "translated": bool(tr),
        "image": mealie_client.image_url(r),
        "prices": prices, "cost": pricing.summary(prices, servings), "steps": steps,
        "servings": servings, "total_time": total_time,
        "owner": owner, "tags": tags,
        "categories": mealie_client.names_of(r, "recipeCategory"),
        "source_book": source_book,
        "source_url": r.get("orgURL") or "",
        "is_selected": db.get_state("selected_slug") == slug,
        "rating": db.get_ratings().get(r["id"]),
    })


def parse_stars(value: str):
    """A rating from a form or URL: 0.5 to 5 in half steps, or None for anything else."""
    try:
        x = float(value)
    except ValueError:
        return None
    return x if 0.5 <= x <= 5 and x * 2 == int(x * 2) else None


@app.post("/rate/{slug}")
def rate_recipe(slug: str, stars: str = Form("")):
    """Set this recipe's star rating; an empty value clears it back to unrated."""
    try:
        recipe_id = mealie_client.get_recipe(slug)["id"]
    except requests.RequestException as e:
        return RedirectResponse(f"/?err={quote(f'שגיאה בשמירת הדירוג: {e}')}",
                                status_code=303)
    db.set_rating(recipe_id, parse_stars(stars))
    return RedirectResponse(f"/recipe/{slug}", status_code=303)


# The shopping-list web app (Firebase Hosting): https://alex-todo-shopping.web.app
TODO_APP_URL = os.environ.get("TODO_APP_URL", "").rstrip("/")


@app.post("/shop/{slug}")
def send_to_shopping_list(slug: str, title: str = Form(""), lines: str = Form("[]")):
    """Hand a recipe's ingredients to the shopping-list app.

    The lines come from the page as shown, so a doubled recipe sends doubled
    amounts. This server sorts them into aisles, then redirects the browser to
    the app's /import page with the result in the URL fragment; the app writes
    them as whoever is signed in there, so no Firebase credentials live here.
    """
    if not TODO_APP_URL:
        return RedirectResponse(f"/?err={quote('חסר TODO_APP_URL בקובץ ה-.env')}",
                                status_code=303)
    try:
        ingredients = [str(x) for x in json.loads(lines) if str(x).strip()]
        items = ai.grocery_list(ingredients).items
    except Exception as e:
        return RedirectResponse(f"/?err={quote(f'שגיאה בהכנת רשימת הקניות: {e}')}",
                                status_code=303)
    if not items:
        return RedirectResponse(f"/?err={quote('לא נמצאו במתכון מצרכים לקנייה')}",
                                status_code=303)
    payload = json.dumps({"recipe": title, "items": [i.model_dump() for i in items]},
                         ensure_ascii=False)
    return RedirectResponse(f"{TODO_APP_URL}/import#{quote(payload, safe='')}",
                            status_code=303)


@app.get("/panel.png")
def panel_preview():
    """What the kitchen panel is showing right now.

    Reads from the same cache the device is served from, without advancing the
    page — so opening the app can never change what is on the wall.
    """
    slug = db.get_state("selected_slug")
    if db.get_state("showing") == "idle":
        png = _idle_png()
        if png:
            return Response(content=png, media_type="image/png",
                            headers={"Cache-Control": "no-store"})
    if not slug or not _cached(slug, False):
        return Response(status_code=204)
    pages = _get_device_pages(slug, False)
    try:
        idx = int(db.get_state("page_index") or 0)
    except ValueError:
        idx = 0
    return Response(content=pages[min(idx, len(pages) - 1)], media_type="image/png",
                    headers={"Cache-Control": "no-store"})


@app.get("/edit/{slug}", response_class=HTMLResponse)
def edit_form(request: Request, slug: str, err: str = "", msg: str = ""):
    try:
        recipe = mealie_client.get_recipe(slug)
    except requests.RequestException as e:
        return RedirectResponse(f"/?err={quote(str(e))}", status_code=303)
    owner, tags = mealie_client.split_owner(mealie_client.names_of(recipe, "tags"))
    return templates.TemplateResponse("edit.html", {
        "request": request,
        "slug": slug,
        "name": recipe.get("name", ""),
        "image": mealie_client.image_url(recipe),
        "owner": owner,
        "owners": mealie_client.OWNERS,
        "tags": ", ".join(tags),
        "categories": ", ".join(mealie_client.names_of(recipe, "recipeCategory")),
        # Owner tags are chosen above, and `trmnl` is a leftover from when the
        # display needed a tag — neither belongs in the free-tag suggestions.
        "all_tags": [t["name"] for t in _safe_organizers("tags")
                     if t["name"] not in mealie_client.OWNERS
                     and t["name"] != mealie_client.DISPLAY_TAG],
        "all_categories": [c["name"] for c in _safe_organizers("categories")],
        "source": recipe.get("orgURL") or "",
        "all_sources": _known_sources(),
        "prices": pricing.match(_shown_ingredients(recipe, db.get_translation(slug)),
                                db.get_prices(recipe["id"])),
        "error": err or None,
        "msg": msg or None,
    })


def _known_sources() -> list[str]:
    """Sources already in use across every recipe — the cookbook-name tags
    (still the source for anything imported in bulk) plus any free-text/URL
    value someone has already typed into a recipe's source field — so the
    edit form can suggest picking an existing one instead of retyping it
    (and, incidentally, so two spellings of the same book don't drift apart).
    Never fatal: an empty suggestion list just means no suggestions offered.
    """
    try:
        items = _all_recipes()
    except requests.RequestException:
        return sorted(SOURCE_BOOKS)
    used = {(r.get("orgURL") or "").strip() for r in items}
    used.discard("")
    return sorted(SOURCE_BOOKS | used)


def _safe_organizers(kind: str) -> list[dict]:
    """Existing tags/categories for the suggestion chips; never fatal if Mealie
    hiccups, since they are only a convenience."""
    try:
        return (mealie_client.list_tags() if kind == "tags"
                else mealie_client.list_categories())
    except requests.RequestException:
        return []


@app.post("/edit/{slug}")
def edit_save(slug: str, name: str = Form(""), owner: str = Form(""),
              tags: str = Form(""), categories: str = Form(""), source: str = Form("")):
    def split(value: str) -> list[str]:
        # Accept commas or newlines; people type both.
        return [p.strip() for p in value.replace("\n", ",").split(",") if p.strip()]

    try:
        new_slug = slug
        if name.strip():
            new_slug = mealie_client.rename_recipe(slug, name.strip()) or slug
        tag_names = split(tags)
        if owner.strip():
            tag_names.append(owner.strip())
        mealie_client.set_organizers(new_slug, tag_names, split(categories))
        # A blank value clears it deliberately — same field doubles as "unset
        # the source" when someone empties it out.
        mealie_client.set_source_url(new_slug, source.strip())
    except requests.RequestException as e:
        return RedirectResponse(f"/edit/{slug}?err={quote(f'שגיאה בשמירה: {e}')}",
                                status_code=303)

    # A rename changes the slug, so anything pointing at the old one must follow
    # or the panel would keep serving a recipe that no longer exists.
    if new_slug != slug:
        _clear_cache(slug)
        if db.get_state("selected_slug") == slug:
            _select(new_slug)
    else:
        _clear_cache(slug)
        _thread(_warm, args=(new_slug,), daemon=True).start()
    return RedirectResponse(f"/?msg={quote('המתכון עודכן')}", status_code=303)


@app.post("/edit/{slug}/photo")
async def edit_photo(slug: str, photo: UploadFile = File(...)):
    """Attach or replace this recipe's photo by hand.

    A separate route rather than a field on the main edit form: that form
    posts as plain urlencoded today, and a file input needs multipart — easier
    to keep as its own small form than to change the encoding (and payload
    size) of every edit save.
    """
    if not photo.filename:
        return RedirectResponse(f"/edit/{slug}?err={quote('לא נבחרה תמונה')}", status_code=303)
    try:
        mealie_client.set_recipe_image(slug, await photo.read(), photo.filename)
    except requests.RequestException as e:
        return RedirectResponse(f"/edit/{slug}?err={quote(f'שגיאה בהעלאת התמונה: {e}')}",
                                status_code=303)
    return RedirectResponse(f"/edit/{slug}?msg={quote('התמונה עודכנה')}", status_code=303)


@app.post("/edit/{slug}/prices")
def edit_prices(slug: str, line: list[str] = Form([]), price: list[str] = Form([])):
    """Save what each ingredient line costs, against the text it has now.

    Its own form, like the photo: the main save talks to Mealie and may rename
    the recipe, and prices are not Mealie's business.
    """
    try:
        recipe_id = mealie_client.get_recipe(slug)["id"]
    except requests.RequestException as e:
        return RedirectResponse(f"/edit/{slug}?err={quote(f'שגיאה בשמירה: {e}')}",
                                status_code=303)
    db.set_prices(recipe_id, [{"line": l, "price": pricing.parse_price(p)}
                              for l, p in zip(line, price)])
    return RedirectResponse(f"/recipe/{slug}", status_code=303)


@app.post("/delete/{slug}")
def delete_recipe(slug: str):
    try:
        rid = mealie_client.get_recipe(slug).get("id")
        mealie_client.delete_recipe(slug)
    except requests.RequestException as e:
        return RedirectResponse(f"/?err={quote(f'שגיאה במחיקה: {e}')}", status_code=303)
    _clear_cache(slug)
    with db.get_conn() as conn:
        conn.execute("DELETE FROM translations WHERE mealie_slug = %s", (slug,))
    # Out of its book and its cookbooks too, as the app's delete does: nothing
    # would ever notice the row otherwise, and cookbooks would keep counting it.
    if rid:
        books.remove_recipe(rid)
    # If the deleted recipe was on the panel, fall back to whatever is left
    # rather than leaving a selection pointing at nothing.
    if db.get_state("selected_slug") == slug:
        db.set_states({"selected_slug": "", "page_slug": "", "page_index": 0})
        nxt = _selected_slug()
        if nxt:
            _select(nxt)
    return RedirectResponse(f"/?msg={quote('המתכון נמחק')}", status_code=303)


@app.get("/recipe-image/{recipe_id}")
def recipe_image(recipe_id: str):
    """Proxy a Mealie thumbnail so the picker works from any device on the LAN."""
    try:
        data, content_type = mealie_client.fetch_image(recipe_id)
    except requests.RequestException:
        return Response(status_code=404)
    return Response(content=data, media_type=content_type,
                    headers={"Cache-Control": "public, max-age=86400"})


_photo_searching: set[str] = set()
_photo_lock = threading.Lock()


def _ensure_photo(slug: str):
    """Find and attach a stock photo, if this recipe has none yet.

    Best-effort and silent: a recipe with no photo is the status quo this
    falls back to, not a failure worth surfacing. A no-op if PEXELS_API_KEY
    isn't configured, or Mealie already has an image on file.
    """
    with _photo_lock:
        if slug in _photo_searching:
            return
        _photo_searching.add(slug)
    try:
        recipe = mealie_client.get_recipe(slug)
        if recipe.get("image"):
            return
        # Name the dish in English first, and keep the words that a correct
        # photo's caption should contain. If that lookup fails we attach
        # nothing: searching Pexels with a raw Hebrew title still returns a
        # confident-looking wrong dish, and this whole path is silent, so a
        # bad photo would go unnoticed on the wall.
        pq = ai.photo_search_query(recipe.get("name", ""),
                                   mealie_client.ingredient_lines(recipe))
        found = stock_photos.find_photo(pq.query, pq.keywords)
        if found:
            data, filename = found
            mealie_client.set_recipe_image(slug, data, filename)
    except Exception:
        pass
    finally:
        with _photo_lock:
            _photo_searching.discard(slug)


def _autotag(slug: str, owner: str = ""):
    """Ask Claude for a category and tags, then apply them.

    Suggestions, not decisions — the edit page lets the user change anything,
    so a slightly-off tag costs nothing and saves labelling every recipe by
    hand. Any existing tags are kept.
    """
    try:
        recipe = mealie_client.get_recipe(slug)
        meta = ai.suggest_metadata(
            recipe.get("name", ""),
            mealie_client.ingredient_lines(recipe),
            mealie_client.instruction_lines(recipe),
        )
        existing = mealie_client.names_of(recipe, "tags")
        tags = list(dict.fromkeys(existing + meta.tags))
        if owner and owner in mealie_client.OWNERS and owner not in tags:
            tags.append(owner)
        cats = mealie_client.names_of(recipe, "recipeCategory")
        if meta.category and meta.category not in cats:
            cats.append(meta.category)
        mealie_client.set_organizers(slug, tags, cats)
    except Exception:
        pass  # labels are a nicety; never fail an add over them


def _create_from_text(raw: str) -> Optional[str]:
    """Parse free text into a recipe and store it in Mealie. None if it isn't one."""
    return _store_parsed(ai.parse_recipe(raw))


def _create_from_image(data: bytes, content_type: str) -> Optional[str]:
    """Parse a photo (handwritten or printed) into a recipe and store it in Mealie."""
    return _store_parsed(ai.parse_recipe_image(data, content_type))


def _store_parsed(parsed) -> Optional[str]:
    if not parsed.title or not parsed.ingredients:
        return None
    slug = mealie_client.create_recipe(parsed.title)
    mealie_client.fill_recipe(slug, parsed.ingredients, parsed.steps,
                              parsed.servings, parsed.total_time)
    return slug


def _pdf_text(data: bytes) -> str:
    from pypdf import PdfReader
    reader = PdfReader(BytesIO(data))
    return "\n".join((p.extract_text() or "") for p in reader.pages)


# ---------- Device-facing API ----------

def _serve_page(battery_mv: Optional[int], step: int, reset: bool) -> Response:
    """Shared body for the three button endpoints.

    step  +1 next page, -1 previous page, 0 stay put.
    reset start again at page 1 regardless of where we were.
    """
    # A screensaver queued from the web app wins over whatever this button
    # would normally do, then clears itself so the next press resumes the
    # recipe.
    if db.get_state("force_idle") == "1":
        png = _idle_png(battery_mv)
        if png:
            db.set_states({"force_idle": "", "showing": "idle",
                           "idle_shown_date": render._local_now().date().isoformat(),
                           "last_press_at": datetime.now(timezone.utc).isoformat()})
            return Response(content=png, media_type="image/png")

    state = db.get_states(["selected_slug", "page_index", "page_slug"])
    slug = state["selected_slug"] or _selected_slug()
    if not slug:
        return _error_response("no_recipes")
    low_battery = battery_mv is not None and battery_mv < 3300

    # Never render inside a device request: it times out after 15s, so a slow
    # first render would fail and leave the panel stale. Start preparing and say
    # so on the panel, rather than returning 204 and looking broken. Which of
    # the two waits it is decides which screen — they differ by a factor of ten
    # and only one of them is a translation.
    if not _cached(slug, low_battery):
        _thread(_warm, args=(slug,), daemon=True).start()
        return _error_response("preparing" if _has_translation(slug) else "translating")

    pages = _get_device_pages(slug, low_battery)
    if not pages:
        return _error_response("preparing")

    try:
        page_index = int(state["page_index"] or 0)
    except ValueError:
        page_index = 0
    if reset or state["page_slug"] != slug:
        # A freshly chosen recipe starts at its beginning rather than wherever
        # the previous one happened to be paged to.
        page_index = 0
    elif step < 0:
        # Stops at page 1: wrapping sent a "previous" press there to the last page,
        # which read as "the recipe opened on page 4".
        page_index = max(0, min(page_index, len(pages)) - 1)
    else:
        page_index = (page_index + step) % len(pages)
    db.set_states({
        "page_slug": slug,
        "page_index": page_index,
        "last_press_at": datetime.now(timezone.utc).isoformat(),
        "showing": "recipe",
    })
    return Response(content=pages[page_index], media_type="image/png")


@app.get("/device/load.png")
def device_load(battery_mv: Optional[int] = None):
    """KEY1 — the recipe chosen in the app if it hasn't been shown yet,
    otherwise the screensaver.

    Used to be unconditional: every press (re)drew the selected recipe, so
    pressing it while already reading that exact recipe did nothing useful,
    and there was no one-press way to get to the screensaver. Now KEY1 is a
    single button that surfaces new content when the web app has queued any,
    and otherwise goes to the screensaver — "new recipe waiting" beats
    "nothing new", the same priority order the explicit idle-screen button
    already had over an ordinary load.
    """
    if db.get_state("force_idle") != "1":
        selected_at = db.get_state("selected_at")
        last_loaded_at = db.get_state("last_loaded_at")
        # Never loaded before -> fresh regardless (first ever press should
        # show the recipe, not a blank idle screen). Otherwise fresh only if
        # the recipe was chosen after the last time KEY1 actually loaded one.
        fresh = not last_loaded_at or (selected_at is not None and last_loaded_at < selected_at)
        if not fresh:
            png = _idle_png(battery_mv)
            if png:
                db.set_states({"showing": "idle",
                               "idle_shown_date": render._local_now().date().isoformat(),
                               "last_press_at": datetime.now(timezone.utc).isoformat()})
                return Response(content=png, media_type="image/png")
            # No idle screen available (e.g. weather unreachable and no prior
            # one cached) -- fall through and show the recipe rather than
            # leaving the panel with nothing.
    resp = _serve_page(battery_mv, step=0, reset=True)
    # `showing` is only ever set to "recipe" on _serve_page's real-pages
    # branch, never on its preparing/error branches -- so this only marks the
    # load "consumed" once a recipe actually made it to the panel, and a
    # repeated press during translation/preparation keeps retrying instead of
    # silently falling back to the screensaver mid-preparation.
    if db.get_state("showing") == "recipe":
        db.set_state("last_loaded_at", datetime.now(timezone.utc).isoformat())
    return resp


@app.get("/device/prev.png")
def device_prev(battery_mv: Optional[int] = None):
    """KEY2 — previous page."""
    return _serve_page(battery_mv, step=-1, reset=False)


IDLE_AFTER_MINUTES = int(os.environ.get("IDLE_AFTER_MINUTES", "90"))
# Day columns on the idle screen. Four fits the available width comfortably;
# more than that and a column gets too narrow for an event title.
IDLE_CALENDAR_DAYS = int(os.environ.get("IDLE_CALENDAR_DAYS", "5"))
_idle_cache: dict = {}                  # per panel: {"png", "at"}
# Survives a failed forecast request — see _idle_png.
_last_weather: dict = {"data": None}


def _idle_png(battery_mv=None) -> Optional[bytes]:
    """The idle screen, re-rendered at most every 10 minutes.

    The device wakes on a timer to fetch this, and rendering spawns Chromium —
    but the clock and forecast barely change minute to minute, so a short cache
    keeps a timer wake cheap.
    """
    now = datetime.now(timezone.utc)
    cached = _idle_cache.get(db.panel.get())
    if cached and (now - cached["at"]).total_seconds() < 600:
        return cached["png"]
    # A momentary network blip must not cost the panel its weather for the next
    # ten minutes. The forecast is the slowest-changing thing on the screen, so
    # the last good one is a far better answer than an empty strip — which is
    # what a single failed request produced, baked into the cache.
    try:
        weather = ambient.get_weather()
        _last_weather["data"] = weather
    except requests.RequestException:
        weather = _last_weather["data"] or {}
    cals = _calendars()
    png = render.render_idle_png(
        weather, [],
        battery=battery_percent(battery_mv or db.get_state("last_battery_mv")),
        style=_style(),
        days=ambient.get_days(int(_display()["days"]), calendars=cals),
        calendars=cals,
        quote=_quote(),
    )
    _idle_cache[db.panel.get()] = {"png": png, "at": now}
    return png


def _idle_due() -> bool:
    """Whether a timer wake should (re)draw the idle screen.

    False means "leave the panel alone": either someone was using it recently,
    or it is already showing the idle screen *for today* and redrawing would
    cost a refresh to produce the same picture. Once the date has actually
    rolled over, though, the "already idle" screen is now showing a stale
    day/date — that must still count as due, or a panel nobody touches
    overnight (idle since before midnight) never gets told to redraw and sits
    on yesterday until the next button press, possibly days later.
    """
    state = db.get_states(["last_press_at", "showing", "idle_shown_date"])
    after = _display()["idle_after"]
    if after == "never" and state["showing"] != "idle":
        return False
    last = state["last_press_at"]
    if last and after != "never":
        try:
            idle_for = datetime.now(timezone.utc) - datetime.fromisoformat(last)
            if idle_for.total_seconds() < int(after) * 60:
                return False
        except ValueError:
            pass
    if state["showing"] != "idle":
        return True
    return state["idle_shown_date"] != render._local_now().date().isoformat()


OTA_WINDOW_MINUTES = 90


def _ota_armed() -> bool:
    """Whether a firmware update is waiting, so the device should stay awake.

    Making the panel efficient made it almost impossible to flash. A timer wake
    with nothing to show is now about two seconds from boot to deep sleep, and
    an OTA needs the device reachable when `esphome upload` happens to knock —
    a retry loop polling every fifty seconds ran for three hours and never once
    overlapped that window. The only reliable opening was a button press, which
    means asking a human to stand at the panel for every deploy.

    So the server can ask the device to hold the line instead. Armed from the
    web app, expires on its own so a forgotten flag cannot keep the panel awake
    and flatten the battery.
    """
    until = db.get_state("ota_until")
    if not until:
        return False
    try:
        return datetime.now(timezone.utc) < datetime.fromisoformat(until)
    except ValueError:
        return False


@app.post("/settings/ota")
def arm_ota():
    until = datetime.now(timezone.utc) + timedelta(minutes=OTA_WINDOW_MINUTES)
    db.set_states({"ota_until": until.isoformat()})
    return RedirectResponse(
        "/settings?msg=" + quote(f"המסך יישאר ער ב-{OTA_WINDOW_MINUTES} הדקות הבאות "
                         "כדי לאפשר עדכון קושחה"), status_code=303)


@app.post("/settings/ota/cancel")
def cancel_ota():
    db.set_states({"ota_until": ""})
    return RedirectResponse("/settings?msg=" + quote("חלון עדכון הקושחה בוטל"), status_code=303)


@app.get("/device/wake")
def device_wake(battery_mv: Optional[int] = None, cause: str = "load", v: int = 1):
    """First request of every wake: report the battery, get told what to draw.

    Answers with the filename the device should fetch next, or "none" for
    "nothing has changed, go back to sleep".

    This exists because the device cannot tell those two apart on its own.
    ESPHome's `online_image` reports any non-200 to a single `on_error` hook
    with no status code, so the 204 ("keep what you are showing") this server
    used to answer a redundant timer wake with was indistinguishable from the
    server being unreachable — and the device dutifully drew "אין חיבור לשרת"
    over a perfectly good screensaver, every 45 minutes, and got stuck there.

    Deciding here instead means an image request is only ever made when there
    *is* an image, so a failed image fetch now genuinely means a failure. It
    also saves the second request entirely on a no-op timer wake, which is most
    of them on a battery-powered panel.
    """
    if battery_mv is not None:
        _record_battery(battery_mv)
    # A message from the app (queue_message). Once on the panel, the next wake
    # ends it: the timer it slept for, or a button pressed to dismiss it.
    msg = db.get_states(["msg_state", "msg_seconds"])
    if msg["msg_state"] == "shown":
        db.set_states({"msg_state": "", "msg_png": "", "msg_until": ""})
        return PlainTextResponse("back.png")
    # v=3 firmware reads "message.png:<seconds>" and sleeps exactly that long.
    if msg["msg_state"] == "queued" and v >= 3 and cause != "pair":
        return PlainTextResponse(f"message.png:{msg['msg_seconds']}")
    if cause in ("timer", "reset"):
        # A queued screensaver should appear without waiting for a button.
        if db.get_state("force_idle") == "1":
            return PlainTextResponse("idle.png")
        # "reset" is a power-on, a brownout, or the reboot after an OTA — not
        # something anyone asked for. E-ink holds its picture without power, so
        # the panel is still showing whatever it was; redrawing would only lose
        # the reader's place. The firmware used to report these as KEY1, which
        # jumped the panel to the selected recipe every time it rebooted.
        nothing_to_draw = cause == "reset" or not _idle_due()
        if nothing_to_draw:
            # "stay" means nothing to draw, but do not sleep yet. Only ever
            # answered while a firmware update is armed — see _ota_armed — and
            # only to firmware that asked with v>=2. Older firmware treats any
            # reply that is not "none" as a filename to fetch, so answering it
            # "stay" would send it after /device/stay, get a 404, and draw the
            # failure screen. The version marker keeps a new server safe for an
            # old device, which matters because the device can only be updated
            # from the old firmware in the first place.
            return PlainTextResponse("stay" if (v >= 2 and _ota_armed()) else "none")
        return PlainTextResponse("idle.png")
    # A button press always draws something — an error screen if need be. The
    # alternative, answering "nothing", is the failure mode that had us chasing
    # four unrelated faults that all presented as "I pressed it and nothing
    # happened".
    page = cause if cause in ("load", "prev", "next") else "load"
    return PlainTextResponse(f"{page}.png")


MESSAGE_SECONDS = (5, 24 * 3600)


def queue_message(png: bytes, seconds: int):
    """Text or a photo from the app, on the panel's next wake for `seconds`.

    It leaves the recipe, the page and the idle clock alone, so when it ends
    the panel goes back to what it had, or to the calendar if it has been
    untouched for idle_after by then (see device_back)."""
    db.set_states({"msg_png": base64.b64encode(png).decode("ascii"), "msg_seconds": seconds,
                   "msg_state": "queued", "msg_until": ""})


def message_view() -> dict:
    """For the app: "" (none), "queued" (waits for a wake) or "shown" (until `until`)."""
    m = db.get_states(["msg_state", "msg_seconds", "msg_until"])
    return {"state": m["msg_state"] or "", "seconds": int(m["msg_seconds"] or 0),
            "until": m["msg_until"] or None}


@app.get("/device/message.png")
def device_message():
    m = db.get_states(["msg_png", "msg_seconds"])
    if not m["msg_png"]:
        return Response(status_code=204)
    until = datetime.now(timezone.utc) + timedelta(seconds=int(m["msg_seconds"] or 0))
    db.set_states({"msg_state": "shown", "msg_until": until.isoformat()})
    return Response(content=base64.b64decode(m["msg_png"]), media_type="image/png")


@app.get("/device/back.png")
def device_back(battery_mv: Optional[int] = None):
    """After a message: the screen it covered. The calendar if that was it, if
    one was queued meanwhile, or if the panel has gone untouched for idle_after
    (the usual rule); otherwise the recipe page it was on, not advanced."""
    if db.get_state("showing") == "idle" or db.get_state("force_idle") == "1" or _idle_due():
        png = _idle_png(battery_mv)
        if png:
            db.set_states({"force_idle": "", "showing": "idle",
                           "idle_shown_date": render._local_now().date().isoformat()})
            return Response(content=png, media_type="image/png")
    state = db.get_states(["page_slug", "page_index"])
    low_battery = battery_mv is not None and battery_mv < 3300
    slug = state["page_slug"]
    if slug and _cached(slug, low_battery):
        pages = _get_device_pages(slug, low_battery)
        if pages:
            try:
                idx = int(state["page_index"] or 0)
            except ValueError:
                idx = 0
            return Response(content=pages[min(idx, len(pages) - 1)], media_type="image/png")
    png = _idle_png(battery_mv)
    return Response(content=png, media_type="image/png") if png else Response(status_code=204)


@app.get("/device/idle.png")
def device_idle(battery_mv: Optional[int] = None):
    """Timer wake: show weather and calendar instead of a stale recipe.

    Re-checks _idle_due so an older firmware that fetches this directly, without
    asking /device/wake first, still behaves.
    """
    if db.get_state("force_idle") == "1":
        db.set_states({"force_idle": ""})
    elif not _idle_due():
        return Response(status_code=204)
    png = _idle_png(battery_mv)
    if not png:
        return Response(status_code=204)
    db.set_states({"showing": "idle", "idle_shown_date": render._local_now().date().isoformat()})
    return Response(content=png, media_type="image/png")


@app.get("/device/keypress")
def device_keypress(pin: int):
    """Diagnostic: which physical button is wired to which GPIO.

    Reported over HTTP rather than the serial log because the device wakes,
    acts and sleeps faster than a serial session can attach — earlier attempts
    to map the buttons kept missing the presses entirely.
    """
    db.set_states({"last_keypress_pin": pin,
                   "last_keypress_at": datetime.now(timezone.utc).isoformat()})
    return Response(status_code=204)


@app.get("/device/next.png")
def device_next(battery_mv: Optional[int] = None):
    """KEY3 — advance one page through the selected recipe.

    The button used to jump to a different recipe, which made long recipes
    unusable — most of the text was simply never reachable. Now the recipe is
    chosen in the web UI and the button pages through it, wrapping back to the
    first page at the end.

    Shares _serve_page with the other two keys. It used to have its own copy of
    that logic, which had drifted: this one still answered 204 when the recipe
    was not yet rendered, so the panel changed nothing and the press looked
    dead. The shared path puts "the recipe is being prepared" on the screen
    instead.
    """
    return _serve_page(battery_mv, step=1, reset=False)


@app.get("/device/current.png")
def device_current(battery_mv: Optional[int] = None):
    """The current page without advancing — for refreshes that aren't a press."""
    slug = _selected_slug()
    if not slug:
        return Response(status_code=204)
    low_battery = battery_mv is not None and battery_mv < 3300
    pages = _get_device_pages(slug, low_battery)
    if not pages:
        return Response(status_code=204)
    try:
        page_index = int(db.get_state("page_index") or 0)
    except ValueError:
        page_index = 0
    return Response(content=pages[min(page_index, len(pages) - 1)], media_type="image/png")


@app.get("/device/battery")
def device_battery(battery_mv: int):
    _record_battery(battery_mv)
    return Response(status_code=204)


# ---------- JSON API for the Android/web app (/api/v1) ----------
# Kept in api.py; this is the only line app.py needs. It is also what Tailscale
# Funnel exposes, and api.register adds the guard that keeps the pages above
# (and /device/*) LAN-only.
import api  # noqa: E402

api.register(app)
