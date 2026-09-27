"""Pexels lookup for recipes that have no photo of their own.

Pexels rather than Unsplash or an AI image model: its license is the
simplest (free, commercial use allowed, no attribution required to display),
and a real photo of the dish beats a generated guess for accuracy. Silent and
best-effort throughout — a recipe with no photo yet is the status quo this
falls back to, not a new failure mode worth surfacing to the user.
"""
import os
import re
from typing import Optional, Sequence

import requests
from dotenv import load_dotenv

load_dotenv()

PEXELS_API_KEY = os.environ.get("PEXELS_API_KEY", "")

_session = requests.Session()
if PEXELS_API_KEY:
    _session.headers.update({"Authorization": PEXELS_API_KEY})


def _matches(alt: str, keywords: Sequence[str]) -> bool:
    """Does this photo's caption actually describe the dish we asked for?

    Whole-word matching, so 'pea' doesn't accept a photo of peanuts. A
    multi-word keyword ('slow cooked') has to have all of its words present,
    rather than silently never matching a set of single words.
    """
    words = set(re.findall(r"[a-z]+", (alt or "").lower()))
    for k in keywords:
        parts = re.findall(r"[a-z]+", (k or "").lower())
        if parts and all(part in words for part in parts):
            return True
    return False


def find_photo(query: str, keywords: Sequence[str] = ()) -> Optional[tuple[bytes, str]]:
    """A landscape photo matching `query`, as (bytes, filename), or None.

    None both when nothing matched and when PEXELS_API_KEY isn't configured —
    the feature is opt-in by setting the key, not a hard dependency.

    Pexels always returns *something*, ranked by a loose relevance its API
    doesn't score for us, so taking result #1 unconditionally attaches a
    photograph of cherries to a beet kubbeh. When `keywords` are given, a
    candidate is only accepted if its caption contains one of them, and we
    return None rather than settle — on this project a photo of the wrong
    dish is worse than no photo at all. Passing no keywords keeps the old
    take-the-first-hit behaviour.
    """
    if not PEXELS_API_KEY or not query.strip():
        return None
    try:
        resp = _session.get(
            "https://api.pexels.com/v1/search",
            # Several candidates, since the best caption match is often not
            # the top hit; still one request.
            params={"query": query, "per_page": 15 if keywords else 1,
                    "orientation": "landscape"},
            timeout=15,
        )
        resp.raise_for_status()
        photos = resp.json().get("photos") or []
        if keywords:
            photos = [p for p in photos if _matches(p.get("alt") or "", keywords)]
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
