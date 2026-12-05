"""Postgres on the Pi (recipe-db): the Hebrew translations, prices, ratings
and small device state. Mealie is the recipe source of truth (title,
ingredients, steps, tags); this keeps only what Claude produced from it, so a
recipe is never translated again unless its content changes. The app's books,
friends and comments are in books.py, pushes in push.py."""
import contextvars
import json
import os
from contextlib import contextmanager

from dotenv import load_dotenv
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

load_dotenv()

DATABASE_URL = os.environ["DATABASE_URL"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS translations (
    mealie_slug TEXT PRIMARY KEY,
    title_he TEXT NOT NULL,
    ingredients_he TEXT NOT NULL,   -- one item per line
    steps_he TEXT NOT NULL,         -- one step per line
    servings TEXT,
    time_minutes TEXT,
    source_updated_at TEXT,         -- fingerprint of the translated content (app._ensure_translated); older rows: Mealie's updatedAt
    translated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- The app in Russian or English: each recipe translated once from its Hebrew
-- (the master copy: edited, metric, priced), kept until the Hebrew changes.
CREATE TABLE IF NOT EXISTS lang_translations (
    mealie_slug TEXT NOT NULL,
    lang TEXT NOT NULL,             -- 'ru' or 'en'
    title TEXT NOT NULL,
    ingredients TEXT,               -- one item per line; NULL while only the title is done (a list asked)
    steps TEXT,
    servings TEXT,
    time_text TEXT,
    he_hash TEXT NOT NULL,          -- of the Hebrew it was made from; another one means stale
    PRIMARY KEY (mealie_slug, lang)
);

-- Short labels (tags, book names, cookbook titles) and other app text in
-- each language, translated once: {source text -> text} per language.
CREATE TABLE IF NOT EXISTS term_translations (
    lang   TEXT NOT NULL,
    source TEXT NOT NULL,
    text   TEXT NOT NULL,
    PRIMARY KEY (lang, source)
);

CREATE TABLE IF NOT EXISTS state (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS prices (
    recipe_id TEXT PRIMARY KEY,     -- Mealie's recipe id: unlike the slug, it survives a rename
    lines TEXT NOT NULL             -- JSON [{"line": text when priced, "price": shekels or null}], by ingredient position
);

CREATE TABLE IF NOT EXISTS ratings (
    recipe_id TEXT PRIMARY KEY,     -- Mealie's recipe id, like prices; no row means not rated
    stars REAL NOT NULL             -- 0.5 to 5 in half steps
);
"""

# Opened lazily (on the FastAPI startup hook) so importing this module doesn't
# require a live DB connection.
pool = ConnectionPool(DATABASE_URL, min_size=1, max_size=4, open=False, kwargs={"row_factory": dict_row})


@contextmanager
def get_conn():
    # pool.connection() commits on a clean exit and rolls back on exception.
    with pool.connection() as conn:
        yield conn


def init_db():
    pool.open(wait=True)
    with get_conn() as conn:
        conn.execute(SCHEMA)


def get_translation(slug: str):
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM translations WHERE mealie_slug = %s", (slug,)
        ).fetchone()


def upsert_translation(
    slug, title_he, ingredients_he, steps_he, servings, time_minutes, source_updated_at
):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO translations "
            "(mealie_slug, title_he, ingredients_he, steps_he, servings, time_minutes, "
            " source_updated_at, translated_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, now()) "
            "ON CONFLICT (mealie_slug) DO UPDATE SET "
            "  title_he=excluded.title_he, ingredients_he=excluded.ingredients_he, "
            "  steps_he=excluded.steps_he, servings=excluded.servings, "
            "  time_minutes=excluded.time_minutes, source_updated_at=excluded.source_updated_at, "
            "  translated_at=now()",
            (slug, title_he, ingredients_he, steps_he, servings, time_minutes, source_updated_at),
        )


def restamp_translation(slug, stamp):
    with get_conn() as conn:
        conn.execute("UPDATE translations SET source_updated_at = %s WHERE mealie_slug = %s",
                     (stamp, slug))


def list_translations():
    with get_conn() as conn:
        return conn.execute("SELECT * FROM translations ORDER BY translated_at DESC").fetchall()


def delete_translation(slug):
    """Drop a cached translation.

    Needed because Mealie re-slugs a recipe when it is renamed: the translation
    is still correct but is filed under a slug that no longer resolves, and the
    recipe it belongs to looks untranslated. See rename_recipes.py, which moves
    the row and then deletes the stale key.
    """
    with get_conn() as conn:
        conn.execute("DELETE FROM translations WHERE mealie_slug = %s", (slug,))


def get_lang(slug, lang):
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM lang_translations WHERE mealie_slug = %s AND lang = %s", (slug, lang)
        ).fetchone()


def list_lang(lang) -> dict:
    """{slug: row} of every recipe translated (or titled) in [lang]."""
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM lang_translations WHERE lang = %s", (lang,)).fetchall()
    return {r["mealie_slug"]: r for r in rows}


def upsert_lang(slug, lang, title, he_hash, ingredients=None, steps=None, servings=None,
                time_text=None):
    """A title-only row (ingredients None) never overwrites a full one made
    from the same Hebrew."""
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO lang_translations "
            "(mealie_slug, lang, title, ingredients, steps, servings, time_text, he_hash) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (mealie_slug, lang) DO UPDATE SET "
            "  title=excluded.title, ingredients=excluded.ingredients, steps=excluded.steps, "
            "  servings=excluded.servings, time_text=excluded.time_text, he_hash=excluded.he_hash "
            "WHERE excluded.ingredients IS NOT NULL "
            "   OR lang_translations.he_hash <> excluded.he_hash "
            "   OR lang_translations.ingredients IS NULL",
            (slug, lang, title, ingredients, steps, servings, time_text, he_hash),
        )


def get_terms(lang, sources) -> dict:
    """{source: text} for those already translated into [lang]."""
    if not sources:
        return {}
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT source, text FROM term_translations WHERE lang = %s AND source = ANY(%s)",
            (lang, list(sources))).fetchall()
    return {r["source"]: r["text"] for r in rows}


def put_terms(lang, pairs: dict):
    if not pairs:
        return
    with get_conn() as conn:
        for source, text in pairs.items():
            conn.execute(
                "INSERT INTO term_translations (lang, source, text) VALUES (%s, %s, %s) "
                "ON CONFLICT (lang, source) DO UPDATE SET text = excluded.text",
                (lang, source, text))


def get_prices(recipe_id) -> list[dict]:
    """Saved ingredient prices for a recipe; see pricing.py for how they are matched."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT lines FROM prices WHERE recipe_id = %s", (recipe_id,)
        ).fetchone()
    return json.loads(row["lines"]) if row else []


# ponytail: a deleted recipe's row stays behind (a few hundred bytes); delete it
# by id in app.delete_recipe if that ever matters.
def set_prices(recipe_id, lines: list[dict]):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO prices (recipe_id, lines) VALUES (%s, %s) "
            "ON CONFLICT (recipe_id) DO UPDATE SET lines = excluded.lines",
            (recipe_id, json.dumps(lines, ensure_ascii=False)),
        )


def get_ratings() -> dict:
    """{recipe_id: stars} for every rated recipe."""
    with get_conn() as conn:
        rows = conn.execute("SELECT recipe_id, stars FROM ratings").fetchall()
    return {r["recipe_id"]: r["stars"] for r in rows}


# shortcut: like prices, a deleted recipe's row stays behind; harmless.
def set_rating(recipe_id, stars):
    """Save a rating, or clear it when `stars` is None."""
    with get_conn() as conn:
        if stars is None:
            conn.execute("DELETE FROM ratings WHERE recipe_id = %s", (recipe_id,))
        else:
            conn.execute(
                "INSERT INTO ratings (recipe_id, stars) VALUES (%s, %s) "
                "ON CONFLICT (recipe_id) DO UPDATE SET stars = excluded.stars",
                (recipe_id, stars),
            )


# One server, several panels. Each panel's own state (what it shows, its
# battery, calendars, style, pairing) is kept under "panel:<id>:<key>"; the
# first panel, which sends no ?panel=, keeps the plain keys it always had.
# Which panel a call is for is set per request (api.unlinked_panel) or with
# on_panel().
panel = contextvars.ContextVar("panel", default="")
PANEL_KEYS = {
    "calendars", "charged_at", "font_family", "font_scale", "force_idle", "idle_shown_date",
    "last_battery_mv", "last_keypress_at", "last_keypress_pin", "last_loaded_at",
    "last_press_at", "last_seen_at", "ota_until", "page_index", "page_slug", "panel_book",
    "panel_pair_code", "panel_pair_until", "panel_prev_book", "quote_pick", "quotes", "recipe_scale", "ref_at",
    "ref_pct", "selected_at", "selected_slug", "showing",
}


def _k(key: str) -> str:
    p = panel.get()
    return f"panel:{p}:{key}" if p and key in PANEL_KEYS else key


@contextmanager
def on_panel(p: str):
    token = panel.set(p)
    try:
        yield
    finally:
        panel.reset(token)


def get_state(key, default=None):
    with get_conn() as conn:
        row = conn.execute("SELECT value FROM state WHERE key = %s", (_k(key),)).fetchone()
        return row["value"] if row else default


def get_states(keys: list[str]) -> dict:
    """Several state values in one round trip."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT key, value FROM state WHERE key = ANY(%s)", ([_k(k) for k in keys],)
        ).fetchall()
    found = {r["key"]: r["value"] for r in rows}
    return {k: found.get(_k(k)) for k in keys}


def set_states(values: dict):
    """Write several state values in one round trip. See get_states."""
    if not values:
        return
    items = [(_k(k), v) for k, v in values.items()]
    placeholders = ", ".join(["(%s, %s)"] * len(items))
    params = [str(v) for pair in items for v in pair]
    with get_conn() as conn:
        conn.execute(
            f"INSERT INTO state (key, value) VALUES {placeholders} "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            params,
        )


def set_state(key, value):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO state (key, value) VALUES (%s, %s) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (_k(key), str(value)),
        )
