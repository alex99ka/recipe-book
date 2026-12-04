"""Rendered panel pages, kept on disk so they are rendered once and only once.

Rendering a recipe means launching Chromium, laying the Hebrew out, measuring
every list item to paginate it, screenshotting each page and dithering it — a
few seconds per recipe. That was held in a process-local dict, which meant every
deploy, reboot and crash threw the lot away, and the next button press in the
kitchen got "preparing…" for something that had been rendered a dozen times
before.

A page is ~6-15KB and the Pi has a disk, so there is no reason to ever render
the same page twice. Entries are keyed by everything that changes the pixels —
recipe, low-battery banner, font, font size, quantity multiplier — so changing
the font produces new files rather than stale ones, and changing back is
instant because the old set is still there.

Cache directory must be a Docker volume. It is mounted from the host in
deploy/recipe-server/docker-compose.yml; without that, `docker compose up
--build` would silently empty it, which is exactly the class of surprise this
module exists to remove.
"""
import hashlib
import os
import re
import shutil
from pathlib import Path

CACHE_DIR = Path(os.environ.get("PAGE_CACHE_DIR", "/app/cache/pages"))

# Slugs come from Mealie and are already lowercase-and-hyphens, but they are
# going into a path, so they get filtered anyway rather than trusted.
_SAFE = re.compile(r"[^a-z0-9._-]+")

# Part of every key: bump when the renderer itself draws differently, so the
# old pages are rendered again. 2: the fonts actually load (render._font_src).
# 3: scaled spoons and cups convert (8 tbsp is 1/2 cup).
VERSION = "3"


def _entry(slug: str, low_battery: bool, font: str, scale, qty_scale) -> Path:
    """One directory per distinct rendering of one recipe.

    The slug is kept readable in the name (rather than folded into the hash) so
    that clearing one recipe is a glob, and so a human looking in the directory
    can tell what is in it.
    """
    safe = _SAFE.sub("-", (slug or "").lower())[:60] or "unknown"
    digest = hashlib.sha256(
        "|".join([slug, str(bool(low_battery)), str(font), str(scale), str(qty_scale), VERSION])
        .encode("utf-8")
    ).hexdigest()[:16]
    return CACHE_DIR / f"{safe}__{digest}"


def load(slug: str, low_battery: bool, font: str, scale, qty_scale) -> list[bytes] | None:
    """Every page of this rendering, in order, or None if it is not cached."""
    path = _entry(slug, low_battery, font, scale, qty_scale)
    if not path.is_dir():
        return None
    files = sorted(path.glob("*.png"))
    if not files:
        return None
    try:
        return [f.read_bytes() for f in files]
    except OSError:
        # A half-written entry (killed mid-store) is not worth recovering.
        shutil.rmtree(path, ignore_errors=True)
        return None


def store(slug: str, low_battery: bool, font: str, scale, qty_scale,
          pages: list[bytes]) -> None:
    """Write a rendering, replacing any previous one.

    Written to a sibling temporary directory and moved into place, so a reader
    never sees an entry with only half its pages in it — a recipe that appeared
    to be two pages long when it is five would silently hide its own method.
    """
    if not pages:
        return
    path = _entry(slug, low_battery, font, scale, qty_scale)
    tmp = path.with_name(path.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        tmp.mkdir(parents=True, exist_ok=True)
        for i, png in enumerate(pages, start=1):
            (tmp / f"{i:03d}.png").write_bytes(png)
        shutil.rmtree(path, ignore_errors=True)
        tmp.rename(path)
    except OSError:
        # A full disk or a permissions problem must not break the panel: the
        # in-memory cache still has these pages, they are just not durable.
        shutil.rmtree(tmp, ignore_errors=True)


def has(slug: str, low_battery: bool, font: str, scale, qty_scale) -> bool:
    path = _entry(slug, low_battery, font, scale, qty_scale)
    return path.is_dir() and any(path.glob("*.png"))


def clear(slug: str) -> int:
    """Drop every rendering of one recipe — it has been edited or retranslated.

    Returns how many were removed. All styles go, not just the current one:
    the pixels are wrong in every style once the words change.
    """
    safe = _SAFE.sub("-", (slug or "").lower())[:60] or "unknown"
    removed = 0
    for path in CACHE_DIR.glob(f"{safe}__*"):
        shutil.rmtree(path, ignore_errors=True)
        removed += 1
    return removed


def stats() -> dict:
    """Entry count, page count and bytes on disk — for the settings panel."""
    entries = pages = size = 0
    slugs = set()
    if CACHE_DIR.is_dir():
        for path in CACHE_DIR.iterdir():
            if not path.is_dir() or path.name.endswith(".tmp"):
                continue
            files = list(path.glob("*.png"))
            if not files:
                continue
            entries += 1
            pages += len(files)
            size += sum(f.stat().st_size for f in files)
            slugs.add(path.name.rsplit("__", 1)[0])
    return {"entries": entries, "pages": pages, "recipes": len(slugs),
            "megabytes": round(size / 1_048_576, 1)}
