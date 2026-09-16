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

import requests
from dotenv import load_dotenv

load_dotenv()

MEALIE_URL = os.environ["MEALIE_URL"].rstrip("/")
MEALIE_API_TOKEN = os.environ["MEALIE_API_TOKEN"]
DISPLAY_TAG = os.environ.get("MEALIE_DISPLAY_TAG", "trmnl")

_session = requests.Session()
_session.headers.update({"Authorization": f"Bearer {MEALIE_API_TOKEN}"})


def list_display_recipes() -> list[dict]:
    """Recipe summaries tagged for the e-ink display, oldest first (a stable cycle order)."""
    resp = _session.get(
        f"{MEALIE_URL}/api/recipes",
        params={
            "tags": [DISPLAY_TAG],
            "perPage": 200,
            "orderBy": "createdAt",
            "orderDirection": "asc",
        },
        timeout=10,
    )
    resp.raise_for_status()
    return resp.json()["items"]


def list_all_recipes(search: str = "") -> list[dict]:
    """Every recipe, newest first — what the picker UI shows.

    The display used to require a `trmnl` tag, which meant "add a recipe" was a
    two-step job with a piece of jargon in the middle. Choosing a recipe in the
    UI replaces that entirely, so the gallery lists everything.
    """
    params = {"perPage": 200, "orderBy": "createdAt", "orderDirection": "desc"}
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
    recipe["recipeIngredient"] = [
        {"note": line, "display": line, "title": None, "unit": None,
         "food": None, "quantity": 1, "originalText": line}
        for line in ingredients
    ]
    recipe["recipeInstructions"] = [{"title": "", "text": line} for line in steps]
    if servings:
        recipe["recipeYield"] = servings
    if total_time:
        recipe["totalTime"] = total_time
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
    return f"/recipe-image/{rid}"


def fetch_image(recipe_id: str) -> tuple[bytes, str]:
    """Raw thumbnail bytes plus content type, fetched server-side from Mealie."""
    resp = _session.get(
        f"{MEALIE_URL}/api/media/recipes/{recipe_id}/images/min-original.webp",
        timeout=15,
    )
    resp.raise_for_status()
    return resp.content, resp.headers.get("Content-Type", "image/webp")


def get_recipe(slug: str) -> dict:
    """Full recipe detail: name, recipeIngredient[], recipeInstructions[], updatedAt, ..."""
    resp = _session.get(f"{MEALIE_URL}/api/recipes/{slug}", timeout=10)
    resp.raise_for_status()
    return resp.json()


def ingredient_lines(recipe: dict) -> list[str]:
    """Flatten Mealie's structured ingredients to plain display lines."""
    return [ing["display"] for ing in recipe.get("recipeIngredient", []) if ing.get("display")]


def instruction_lines(recipe: dict) -> list[str]:
    """Flatten Mealie's structured steps to plain text lines."""
    return [step["text"] for step in recipe.get("recipeInstructions", []) if step.get("text")]
