"""Recipe books: which household (or person) owns which Mealie recipe.

Mealie stays a single group and a private backend; ownership lives here. Each
recipe belongs to exactly one book, and a copy sent to a friend is a new Mealie
recipe with its own id. So the recipe-keyed tables that already exist (prices,
ratings, translations) are per book without any change.

Book keys:
  household:<id>:<createdAt>   a to-do app household. createdAt is part of the
                               key, the way the to-do rules bind lists to it, so
                               a household recreated under a deleted one's id
                               does not inherit its book.
  user:<uid>                   someone in no household.
"""
import hashlib
import hmac
import secrets
from datetime import datetime, timezone
from typing import Optional

import accounts
import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS books (
    book_key   TEXT PRIMARY KEY,
    kind       TEXT NOT NULL,            -- 'household' | 'user'
    title      TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS book_recipes (
    recipe_id    TEXT PRIMARY KEY,       -- Mealie's id: survives renames
    slug         TEXT NOT NULL,          -- Mealie's slug, kept current on rename
    book_key     TEXT NOT NULL REFERENCES books(book_key),
    added_by_uid TEXT NOT NULL DEFAULT '',
    added_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    copied_from  TEXT                    -- original recipe id, for a copy sent by a friend
);
CREATE INDEX IF NOT EXISTS book_recipes_book ON book_recipes (book_key);
-- Not unique: Mealie can hand a deleted recipe's slug to a new one before we
-- notice the deletion. Lookups by slug always confirm the id (api._get).
CREATE INDEX IF NOT EXISTS book_recipes_slug ON book_recipes (slug);

-- Recipes created through the API, per book per month, for the cost cap.
CREATE TABLE IF NOT EXISTS book_usage (
    book_key TEXT NOT NULL,
    month    TEXT NOT NULL,              -- 'YYYY-MM' (UTC)
    creates  INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (book_key, month)
);

-- Everyone who has used the API, for display names (a friend's name on a sent
-- recipe) and for the allowlist once friend invites exist.
CREATE TABLE IF NOT EXISTS app_users (
    uid        TEXT PRIMARY KEY,
    email      TEXT NOT NULL DEFAULT '',
    name       TEXT NOT NULL DEFAULT '',
    invited_by TEXT,                     -- set when they joined through a friend invite
    first_seen TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen  TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""


def init_schema():
    with db.get_conn() as conn:
        conn.execute(SCHEMA)


# ---------- keys ----------

def household_key(h: accounts.Household) -> str:
    return f"household:{h.id}:{h.created_at}"


def user_key(uid: str) -> str:
    return f"user:{uid}"


def books_for(user: accounts.User) -> list[dict]:
    """The books this user may open, ensuring each exists. Households first
    (oldest first); a personal book only when they are in no household."""
    out = [{"key": household_key(h), "kind": "household", "title": h.name or "הבית"}
           for h in accounts.households_for(user.uid)]
    if not out:
        out.append({"key": user_key(user.uid), "kind": "user",
                    "title": user.name or "הספר שלי"})
    for b in out:
        ensure_book(b["key"], b["kind"], b["title"])
    return out


def ensure_book(key: str, kind: str, title: str):
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO books (book_key, kind, title) VALUES (%s, %s, %s) "
            "ON CONFLICT (book_key) DO UPDATE SET title = excluded.title",
            (key, kind, title))


# ---------- ownership ----------

def add_recipe(recipe_id: str, slug: str, book_key: str, uid: str = "",
               copied_from: Optional[str] = None):
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO book_recipes (recipe_id, slug, book_key, added_by_uid, copied_from) "
            "VALUES (%s, %s, %s, %s, %s) "
            "ON CONFLICT (recipe_id) DO UPDATE SET slug = excluded.slug",
            (recipe_id, slug, book_key, uid, copied_from))


def owner_of(recipe_id: str) -> Optional[dict]:
    with db.get_conn() as conn:
        return conn.execute("SELECT * FROM book_recipes WHERE recipe_id = %s",
                            (recipe_id,)).fetchone()


def recipes_in(book_key: str) -> dict[str, dict]:
    """{recipe_id: row} for one book."""
    with db.get_conn() as conn:
        rows = conn.execute("SELECT * FROM book_recipes WHERE book_key = %s",
                            (book_key,)).fetchall()
    return {r["recipe_id"]: r for r in rows}


def owned_ids() -> set[str]:
    with db.get_conn() as conn:
        return {r["recipe_id"] for r in
                conn.execute("SELECT recipe_id FROM book_recipes").fetchall()}


def set_slug(recipe_id: str, slug: str):
    """Mealie re-slugs on rename; keep ours in step."""
    with db.get_conn() as conn:
        conn.execute("UPDATE book_recipes SET slug = %s WHERE recipe_id = %s",
                     (slug, recipe_id))


def remove_recipe(recipe_id: str):
    with db.get_conn() as conn:
        conn.execute("DELETE FROM book_recipes WHERE recipe_id = %s", (recipe_id,))


# ---------- usage cap ----------

def _month() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


def creates_this_month(book_key: str) -> int:
    with db.get_conn() as conn:
        row = conn.execute("SELECT creates FROM book_usage WHERE book_key = %s AND month = %s",
                           (book_key, _month())).fetchone()
    return row["creates"] if row else 0


def count_create(book_key: str):
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO book_usage (book_key, month, creates) VALUES (%s, %s, 1) "
            "ON CONFLICT (book_key, month) DO UPDATE SET creates = book_usage.creates + 1",
            (book_key, _month()))


# ---------- users ----------

def touch_user(user: accounts.User):
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO app_users (uid, email, name) VALUES (%s, %s, %s) "
            "ON CONFLICT (uid) DO UPDATE SET email = excluded.email, "
            "  name = CASE WHEN excluded.name <> '' THEN excluded.name ELSE app_users.name END, "
            "  last_seen = now()",
            (user.uid, user.email, user.name))


def was_invited(uid: str) -> bool:
    with db.get_conn() as conn:
        row = conn.execute("SELECT invited_by FROM app_users WHERE uid = %s", (uid,)).fetchone()
    return bool(row and row["invited_by"])


# ---------- signed image URLs ----------
# An <img> tag cannot send a bearer token, so image URLs carry a signature
# instead: knowing a recipe id is not enough to fetch its photo. The key is
# generated once and kept in the state table, so there is nothing to configure.

_image_key: Optional[bytes] = None


def _key() -> bytes:
    global _image_key
    if _image_key is None:
        with db.get_conn() as conn:
            # DO NOTHING, then read back: if two processes race, both end up
            # with whichever key landed first.
            conn.execute("INSERT INTO state (key, value) VALUES ('image_signing_key', %s) "
                         "ON CONFLICT (key) DO NOTHING", (secrets.token_hex(32),))
        _image_key = bytes.fromhex(db.get_state("image_signing_key"))
    return _image_key


def image_sig(recipe_id: str, version: str) -> str:
    return hmac.new(_key(), f"{recipe_id}:{version}".encode(), hashlib.sha256).hexdigest()[:32]


def image_sig_ok(recipe_id: str, version: str, sig: str) -> bool:
    return hmac.compare_digest(image_sig(recipe_id, version), sig or "")
