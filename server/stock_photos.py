"""Pexels lookup for recipes that have no photo of their own.

Pexels rather than Unsplash or an AI image model: its license is the
simplest (free, commercial use allowed, no attribution required to display),
and a real photo of the dish beats a generated guess for accuracy. Silent and
best-effort throughout — a recipe with no photo yet is the status quo this
falls back to, not a new failure mode worth surfacing to the user.
"""
import os
from typing import Optional

import requests
from dotenv import load_dotenv

load_dotenv()

PEXELS_API_KEY = os.environ.get("PEXELS_API_KEY", "")

_session = requests.Session()
if PEXELS_API_KEY:
    _session.headers.update({"Authorization": PEXELS_API_KEY})


def find_photo(query: str) -> Optional[tuple[bytes, str]]:
    """A landscape photo matching `query`, as (bytes, filename), or None.

    None both when nothing matched and when PEXELS_API_KEY isn't configured —
    the feature is opt-in by setting the key, not a hard dependency.
    """
    if not PEXELS_API_KEY or not query.strip():
        return None
    try:
        resp = _session.get(
            "https://api.pexels.com/v1/search",
            params={"query": query, "per_page": 1, "orientation": "landscape"},
            timeout=15,
        )
        resp.raise_for_status()
        photos = resp.json().get("photos") or []
        if not photos:
            return None
        src = photos[0]["src"]["large"]
        img = _session.get(src, timeout=20)
        img.raise_for_status()
        ext = src.rsplit(".", 1)[-1].split("?")[0].lower()
        if ext not in ("jpg", "jpeg", "png", "webp"):
            ext = "jpg"
        return img.content, f"pexels.{ext}"
    except requests.RequestException:
        return None
