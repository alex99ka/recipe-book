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
