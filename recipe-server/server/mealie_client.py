"""Thin client for Mealie's REST API — Mealie is now the recipe source of
truth (add/edit/import-from-URL there); this server only reads recipes
tagged for the display and hands their content to Claude for translation.

Field names below are confirmed against Mealie's own OpenAPI schema
(GET /openapi.json on a live instance), not guessed:
  - GET /api/recipes returns {"items": [RecipeSummary, ...], ...}
  - GET /api/recipes/{slug} returns a full Recipe with recipeIngredient[]
    (each with a pre-formatted "display" string) and recipeInstructions[]
    (each with a "text" field).

No Mealie SDK dependency — the unofficial Python client is early-beta
(single maintainer, 0.1.x); a handful of `requests` calls against a
documented, stable REST API is more robust for a project this size.
"""
import os
import threading
from typing import Optional

import requests
from dotenv import load_dotenv

load_dotenv()

MEALIE_URL = os.environ["MEALIE_URL"].rstrip("/")
MEALIE_API_TOKEN = os.environ["MEALIE_API_TOKEN"]
DISPLAY_TAG = os.environ.get("MEALIE_DISPLAY_TAG", "trmnl")

class _Limited(requests.Session):
    """At most a few requests at a time. Mealie's database pool is 15
    connections; 195 recipe opens at once (2026-10-15) exhausted it, and Mealie
    then hung until restarted. Extra callers wait here instead."""
    _gate = threading.BoundedSemaphore(6)

    def request(self, *args, **kwargs):
        with self._gate:
            return super().request(*args, **kwargs)


_session = _Limited()
_session.headers.update({"Authorization": f"Bearer {MEALIE_API_TOKEN}"})


def list_all_recipes(search: str = "") -> list[dict]:
    """Every recipe, newest first — what the picker UI shows.

    The display used to require a `trmnl` tag, which meant "add a recipe" was a
    two-step job with a piece of jargon in the middle. Choosing a recipe in the
    UI replaces that entirely, so the gallery lists everything.
    """
    # -1 = all: a cap of 200 hid the oldest recipes (the scanned cookbooks) once there were more.
    params = {"perPage": -1, "orderBy": "createdAt", "orderDirection": "desc"}
    if search:
        params["search"] = search
    resp = _session.get(f"{MEALIE_URL}/api/recipes", params=params, timeout=15)
    resp.raise_for_status()
    return resp.json()["items"]


def create_from_url(url: str) -> str:
    """Import via Mealie's own scraper. Returns the new recipe's slug."""
    resp = _session.post(
        f"{MEALIE_URL}/api/recipes/create/url",
        json={"url": url, "includeTags": False},
        timeout=120,  # scraping a slow site can take a while
    )
    resp.raise_for_status()
    # Mealie returns the slug as a bare JSON string.
    return resp.json() if isinstance(resp.json(), str) else resp.json().get("slug", "")


def create_recipe(name: str) -> str:
    """Create an empty recipe (POST only accepts a name). Returns its slug."""
    resp = _session.post(f"{MEALIE_URL}/api/recipes", json={"name": name}, timeout=30)
    resp.raise_for_status()
    return resp.json() if isinstance(resp.json(), str) else resp.json().get("slug", "")


def fill_recipe(slug: str, ingredients: list[str], steps: list[str],
                servings: str = "", total_time: str = "") -> None:
    """Populate a recipe's body. Mealie's POST only takes a name, so content has
    to go in as a follow-up PUT of the whole object — fetch, mutate, put back."""
    recipe = get_recipe(slug)
    # quantity 0, not 1: our ingredient lines already carry their own amounts
    # as text ("300 גרם טופו"), and Mealie prepends a non-zero quantity to the
    # display string — which produced "1 300 גרם טופו" on every imported recipe.
    # disableAmount tells Mealie to treat these as plain text rather than trying
    # to parse amounts out of them.
    recipe["recipeIngredient"] = [
        {"note": line, "title": None, "unit": None,
         "food": None, "quantity": 0, "originalText": line}
        for line in ingredients
    ]
    settings = recipe.get("settings") or {}
    settings["disableAmount"] = True
    recipe["settings"] = settings
    recipe["recipeInstructions"] = [{"title": "", "text": line} for line in steps]
    if servings:
        recipe["recipeYield"] = servings
    if total_time:
        recipe["totalTime"] = total_time
    resp = _session.put(f"{MEALIE_URL}/api/recipes/{slug}", json=recipe, timeout=30)
    resp.raise_for_status()


def set_source_url(slug: str, url: str) -> None:
    """Record where a recipe came from. Mealie shows orgURL as a source link,
    so a recipe imported from a video keeps a tap-through to the original."""
    recipe = get_recipe(slug)
    recipe["orgURL"] = url
    resp = _session.put(f"{MEALIE_URL}/api/recipes/{slug}", json=recipe, timeout=30)
    resp.raise_for_status()


def image_url(recipe: dict) -> str:
    """Thumbnail path for the picker, or "" when the recipe has no image.

    Deliberately points at this server's own proxy rather than straight at
    Mealie: MEALIE_URL is a container-internal address (http://mealie:9000),
    which no phone on the LAN can resolve. Proxying also means the picker keeps
    working regardless of how Mealie is exposed.
    """
    rid = recipe.get("id")
    if not rid or not recipe.get("image"):
        return ""
    # Mealie gives `image` a new value on every upload (its own frontend uses it
    # the same way). Without it the URL never changes, and the day-long browser
    # cache on /recipe-image kept showing a replaced photo.
    return f"/recipe-image/{rid}?v={recipe['image']}"


def fetch_image(recipe_id: str, name: str = "min-original.webp") -> tuple[bytes, str]:
    """Raw image bytes plus content type, fetched server-side from Mealie: the
    thumbnail, or "original.webp" for the full photo."""
    resp = _session.get(
        f"{MEALIE_URL}/api/media/recipes/{recipe_id}/images/{name}",
        timeout=15,
    )
    resp.raise_for_status()
    return resp.content, resp.headers.get("Content-Type", "image/webp")


def set_recipe_image(slug: str, data: bytes, filename: str) -> None:
    """Upload a photo for a recipe, replacing whatever Mealie has on file.

    `extension` is a required multipart *form field* on this endpoint, not a
    query param — confirmed against a live instance's /openapi.json after the
    query-param version 422'd on every recipe. The first version of this
    function was written without live access and got it wrong; verify any
    future addition to this file against a live schema before trusting it.
    """
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "jpg"
    resp = _session.put(
        f"{MEALIE_URL}/api/recipes/{slug}/image",
        data={"extension": ext},
        files={"image": (filename, data)},
        timeout=30,
    )
    resp.raise_for_status()


def delete_recipe_image(slug: str) -> None:
    """Back to no photo. Checked against a live v3.26 /openapi.json."""
    resp = _session.delete(f"{MEALIE_URL}/api/recipes/{slug}/image", timeout=30)
    resp.raise_for_status()


def get_recipe(slug: str) -> dict:
    """Full recipe detail: name, recipeIngredient[], recipeInstructions[], updatedAt, ..."""
    resp = _session.get(f"{MEALIE_URL}/api/recipes/{slug}", timeout=10)
    resp.raise_for_status()
    return resp.json()


# Owner is stored as an ordinary Mealie tag rather than a bespoke field, so it
# stays visible and filterable inside Mealie itself. The UI presents it as a
# separate choice and keeps these two names out of the free-form tag list.
OWNERS = ["אלכס", "אביטל"]


def delete_recipe(slug: str) -> None:
    resp = _session.delete(f"{MEALIE_URL}/api/recipes/{slug}", timeout=30)
    resp.raise_for_status()


def duplicate_recipe(slug: str, name: str) -> str:
    """A full copy (content and photo) under a new id; returns its slug.
    Body is RecipeDuplicate {name}, checked against a live v3.26 /openapi.json."""
    resp = _session.post(f"{MEALIE_URL}/api/recipes/{slug}/duplicate",
                         json={"name": name}, timeout=60)
    resp.raise_for_status()
    return resp.json()["slug"]


def rename_recipe(slug: str, name: str) -> str:
    """Rename a recipe. Mealie re-slugs on rename, so the new slug is returned."""
    recipe = get_recipe(slug)
    recipe["name"] = name
    resp = _session.put(f"{MEALIE_URL}/api/recipes/{slug}", json=recipe, timeout=30)
    resp.raise_for_status()
    body = resp.json()
    return body.get("slug", slug) if isinstance(body, dict) else slug


def _list_organizer(kind: str) -> list[dict]:
    resp = _session.get(f"{MEALIE_URL}/api/organizers/{kind}",
                        params={"perPage": -1}, timeout=15)
    resp.raise_for_status()
    body = resp.json()
    return body["items"] if isinstance(body, dict) else body


def list_tags() -> list[dict]:
    return _list_organizer("tags")


def list_categories() -> list[dict]:
    return _list_organizer("categories")


def _ensure_organizer(kind: str, name: str) -> Optional[dict]:
    """Find an existing tag/category by name, creating it if needed.

    Mealie wants full objects (with ids) when setting a recipe's organizers, so
    free-typed names have to be resolved to real records first.
    """
    name = name.strip()
    if not name:
        return None
    for item in _list_organizer(kind):
        if item["name"].strip().lower() == name.lower():
            return item
    resp = _session.post(f"{MEALIE_URL}/api/organizers/{kind}",
                         json={"name": name}, timeout=15)
    if resp.status_code == 409:  # created concurrently
        for item in _list_organizer(kind):
            if item["name"].strip().lower() == name.lower():
                return item
    resp.raise_for_status()
    return resp.json()


def set_organizers(slug: str, tags: list[str], categories: list[str]) -> None:
    """Replace a recipe's tags and categories with the given names."""
    recipe = get_recipe(slug)
    recipe["tags"] = [t for t in (_ensure_organizer("tags", n) for n in tags) if t]
    recipe["recipeCategory"] = [
        c for c in (_ensure_organizer("categories", n) for n in categories) if c
    ]
    resp = _session.put(f"{MEALIE_URL}/api/recipes/{slug}", json=recipe, timeout=30)
    resp.raise_for_status()


def names_of(recipe: dict, field: str) -> list[str]:
    """Tag/category names off a recipe object, tolerating either shape Mealie
    returns (summaries and full recipes differ)."""
    out = []
    for item in recipe.get(field) or []:
        if isinstance(item, dict) and item.get("name"):
            out.append(item["name"])
        elif isinstance(item, str):
            out.append(item)
    return out


def split_owner(tags: list[str]) -> tuple[Optional[str], list[str]]:
    """Separate the owner tag from ordinary tags."""
    owner = next((t for t in tags if t in OWNERS), None)
    return owner, [t for t in tags if t not in OWNERS]


def split_source_book(tags: list[str], books: set) -> tuple[Optional[str], list[str]]:
    """Separate a cookbook-source tag (e.g. "טבעוני וטעים") from ordinary tags,
    mirroring split_owner, so the source can be shown/filtered distinctly
    instead of sitting mixed into the generic tag list."""
    book = next((t for t in tags if t in books), None)
    return book, [t for t in tags if t not in books]


def ingredient_lines(recipe: dict) -> list[str]:
    """Flatten Mealie's structured ingredients to plain display lines."""
    return [ing["display"] for ing in recipe.get("recipeIngredient", []) if ing.get("display")]


def instruction_lines(recipe: dict) -> list[str]:
    """Flatten Mealie's structured steps to plain text lines."""
    return [step["text"] for step in recipe.get("recipeInstructions", []) if step.get("text")]


# Mealie's own nutrition fields (strings, per serving); ours -> theirs.
NUTRITION_KEYS = {
    "calories": "calories", "protein": "proteinContent", "carbs": "carbohydrateContent",
    "fat": "fatContent", "fiber": "fiberContent", "sugar": "sugarContent", "sodium": "sodiumContent",
}


def set_nutrition(slug: str, values: dict) -> None:
    """Store per-serving values in Mealie's nutrition block, so a copy keeps them."""
    recipe = get_recipe(slug)
    recipe["nutrition"] = {**(recipe.get("nutrition") or {}),
                           **{NUTRITION_KEYS[k]: str(round(v)) for k, v in values.items()}}
    settings = recipe.get("settings") or {}
    settings["showNutrition"] = True
    recipe["settings"] = settings
    resp = _session.put(f"{MEALIE_URL}/api/recipes/{slug}", json=recipe, timeout=30)
    resp.raise_for_status()


def nutrition_of(recipe: dict) -> Optional[dict]:
    """Ours from Mealie's, or None when it was never estimated."""
    n = recipe.get("nutrition") or {}
    out = {}
    for ours, theirs in NUTRITION_KEYS.items():
        try:
            out[ours] = float(n.get(theirs))
        except (TypeError, ValueError):
            return None
    return out
