"""FastAPI app: syncs Hebrew translations from Mealie-tagged recipes, and
serves the device-facing bitmap API.

Recipe content (add/edit/import-from-URL) is managed in Mealie itself, not
here — this app's job is narrow: watch recipes tagged `MEALIE_DISPLAY_TAG`,
keep a Hebrew translation of each up to date, and hand the current one to
the e-ink device as a PNG.

Run with: uvicorn app:app --host 0.0.0.0 --port 8000
"""
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import anthropic
import requests
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

import ai
import db
import mealie_client
import render

BASE_DIR = Path(__file__).parent

app = FastAPI(title="TRMNL Recipe Book")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

# In-memory render cache, keyed by (slug, low_battery). Cleared per-slug
# whenever that recipe gets a fresh translation (i.e. its Mealie content
# actually changed) — see _clear_cache below.
_bitmap_cache: dict[tuple[str, bool], bytes] = {}


def _clear_cache(slug: str):
    for key in [k for k in _bitmap_cache if k[0] == slug]:
        del _bitmap_cache[key]


@app.on_event("startup")
def startup():
    db.init_db()


def _ensure_translated(slug: str) -> dict:
    """Fetch a recipe from Mealie and (re)translate it if its content changed
    since the last translation. Returns the cached translation row."""
    mealie_recipe = mealie_client.get_recipe(slug)
    updated_at = mealie_recipe.get("updatedAt") or mealie_recipe.get("dateUpdated")
    cached = db.get_translation(slug)
    if cached and cached["source_updated_at"] == updated_at:
        return cached

    ingredients = mealie_client.ingredient_lines(mealie_recipe)
    steps = mealie_client.instruction_lines(mealie_recipe)
    servings = str(mealie_recipe.get("recipeServings") or "")
    time_minutes = str(mealie_recipe.get("totalTime") or mealie_recipe.get("prepTime") or "")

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
        updated_at,
    )
    _clear_cache(slug)
    return db.get_translation(slug)


def _get_device_png(slug: str, low_battery: bool) -> bytes:
    key = (slug, low_battery)
    if key not in _bitmap_cache:
        translation = _ensure_translated(slug)
        _bitmap_cache[key] = render.render_recipe_device_png(translation, low_battery=low_battery)
    return _bitmap_cache[key]


# ---------- Status page (sync visibility, not recipe CRUD — that's Mealie's job) ----------

@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse("/status")


@app.get("/status", response_class=HTMLResponse)
def status_page(request: Request):
    error = None
    rows = []
    try:
        tagged = mealie_client.list_display_recipes()
    except requests.RequestException as e:
        tagged = []
        error = f"Couldn't reach Mealie at {mealie_client.MEALIE_URL}: {e}"
    else:
        translations = {t["mealie_slug"]: t for t in db.list_translations()}
        for recipe in tagged:
            slug = recipe["slug"]
            cached = translations.get(slug)
            updated_at = recipe.get("updatedAt") or recipe.get("dateUpdated")
            if not cached:
                sync_status = "pending"
            elif cached["source_updated_at"] != updated_at:
                sync_status = "stale"
            else:
                sync_status = "translated"
            rows.append({
                "slug": slug,
                "name": recipe["name"],
                "title_he": cached["title_he"] if cached else None,
                "status": sync_status,
                "translated_at": cached["translated_at"] if cached else None,
            })
    return templates.TemplateResponse(
        "status.html",
        {
            "request": request,
            "rows": rows,
            "error": error,
            "mealie_url": mealie_client.MEALIE_URL,
            "display_tag": mealie_client.DISPLAY_TAG,
        },
    )


@app.post("/status/{slug}/retranslate")
def retranslate(slug: str):
    cached = db.get_translation(slug)
    if cached:
        # Force a re-translate even if Mealie's content didn't change.
        with db.get_conn() as conn:
            conn.execute("DELETE FROM translations WHERE mealie_slug = %s", (slug,))
    try:
        _ensure_translated(slug)
    except anthropic.AuthenticationError:
        pass  # surfaced on the status page's own next load via the "pending" state
    return RedirectResponse("/status", status_code=303)


@app.get("/status/{slug}/preview")
def preview(slug: str):
    translation = _ensure_translated(slug)
    png_bytes = render.render_recipe_png(translation)
    return Response(content=png_bytes, media_type="image/png")


# ---------- Device-facing API ----------

@app.get("/device/next.png")
def device_next(battery_mv: Optional[int] = None):
    tagged = mealie_client.list_display_recipes()
    if not tagged:
        return Response(status_code=204)
    slugs = [r["slug"] for r in tagged]
    current = db.get_state("current_recipe_slug")
    if current is not None and current in slugs:
        idx = (slugs.index(current) + 1) % len(slugs)
    else:
        idx = 0
    next_slug = slugs[idx]
    db.set_state("current_recipe_slug", next_slug)
    low_battery = battery_mv is not None and battery_mv < 3300
    return Response(content=_get_device_png(next_slug, low_battery), media_type="image/png")


@app.get("/device/current.png")
def device_current(battery_mv: Optional[int] = None):
    tagged = mealie_client.list_display_recipes()
    if not tagged:
        return Response(status_code=204)
    slugs = [r["slug"] for r in tagged]
    current = db.get_state("current_recipe_slug")
    slug = current if current is not None and current in slugs else slugs[0]
    low_battery = battery_mv is not None and battery_mv < 3300
    return Response(content=_get_device_png(slug, low_battery), media_type="image/png")


@app.get("/device/battery")
def device_battery(battery_mv: int):
    db.set_state("last_battery_mv", battery_mv)
    db.set_state("last_seen_at", datetime.now(timezone.utc).isoformat())
    return Response(status_code=204)
