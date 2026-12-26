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
  shared:<random>              a book people share across households; its
                               members are in book_members.
"""
import dataclasses
import hashlib
import hmac
import json
import secrets
import threading
from datetime import datetime, timezone
from typing import Optional

from psycopg.errors import ForeignKeyViolation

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

-- Cookbooks people make in the app, shared by everyone in the book. They only
-- group the book's own recipes, and a recipe can be in any number of them.
-- (The scanned cookbooks in cookbooks.py are tags and stay separate.)
CREATE TABLE IF NOT EXISTS collections (
    id         BIGSERIAL PRIMARY KEY,
    book_key   TEXT NOT NULL REFERENCES books(book_key),
    title      TEXT NOT NULL,
    created_by TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS collections_book ON collections (book_key);
CREATE TABLE IF NOT EXISTS collection_recipes (
    collection_id BIGINT NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
    -- Deleting the recipe (remove_recipe) drops it from every cookbook.
    recipe_id     TEXT NOT NULL REFERENCES book_recipes(recipe_id) ON DELETE CASCADE,
    added_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (collection_id, recipe_id)
);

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

-- Friends are between accounts, not books, and have nothing to do with
-- households: a friend only ever receives copies.
CREATE TABLE IF NOT EXISTS friend_invites (
    token_hash TEXT PRIMARY KEY,         -- sha256 of the link's token; the token itself is never stored
    from_uid   TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL,
    used_by    TEXT,
    used_at    TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS friendships (
    uid_a      TEXT NOT NULL,
    uid_b      TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (uid_a, uid_b),
    CHECK (uid_a < uid_b)
);

-- What friends sent: the copies are already in the receiver's book; "keep"
-- drops the row, "discard" deletes the copies too.
CREATE TABLE IF NOT EXISTS inbox (
    id            BIGSERIAL PRIMARY KEY,
    to_uid        TEXT NOT NULL,
    from_uid      TEXT NOT NULL,
    book_key      TEXT NOT NULL REFERENCES books(book_key),
    title         TEXT NOT NULL,
    recipe_ids    TEXT[] NOT NULL,       -- the copies; no FK, a copy may be deleted first
    collection_id BIGINT REFERENCES collections(id) ON DELETE SET NULL,  -- a whole cookbook
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS inbox_to ON inbox (to_uid);
ALTER TABLE inbox ADD COLUMN IF NOT EXISTS note TEXT NOT NULL DEFAULT '';
-- Last households Firestore reported for each user (households()).
ALTER TABLE app_users ADD COLUMN IF NOT EXISTS households JSONB;
-- Who a copy was sent to, for naming the conversation on the original.
ALTER TABLE book_recipes ADD COLUMN IF NOT EXISTS sent_to TEXT;
-- "Want to make this week": set by a button or by the shopping list, cleared
-- by "made it" or by showing it on the panel; older than a week counts as unset.
ALTER TABLE book_recipes ADD COLUMN IF NOT EXISTS planned_at TIMESTAMPTZ;

-- Comments on a recipe, seen by everyone in its book. On a copy a friend
-- sent, they are also the conversation with the sender, who sees them on
-- the original (api.comments).
CREATE TABLE IF NOT EXISTS recipe_comments (
    id         BIGSERIAL PRIMARY KEY,
    recipe_id  TEXT NOT NULL REFERENCES book_recipes(recipe_id) ON DELETE CASCADE,
    uid        TEXT NOT NULL,
    body       TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS recipe_comments_recipe ON recipe_comments (recipe_id, created_at);
-- 'comment' or 'suggestion' (a tip for the recipe, shown in its own section).
ALTER TABLE recipe_comments ADD COLUMN IF NOT EXISTS kind TEXT NOT NULL DEFAULT 'comment';

-- Push notifications (push.py): each device's FCM token, and the per-type
-- switches ({"comments": false}; a missing type is on).
CREATE TABLE IF NOT EXISTS push_tokens (
    token      TEXT PRIMARY KEY,
    uid        TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS push_tokens_uid ON push_tokens (uid);
ALTER TABLE app_users ADD COLUMN IF NOT EXISTS notify JSONB;
-- Blocked from the admin screen (api.admin_users): every call is refused.
ALTER TABLE app_users ADD COLUMN IF NOT EXISTS blocked BOOLEAN NOT NULL DEFAULT false;

-- A cover photo someone chose for a cookbook (webp, already shrunk); without
-- one, the newest recipe's photo is the cover. cover_v changes with it.
ALTER TABLE collections ADD COLUMN IF NOT EXISTS cover BYTEA;
ALTER TABLE collections ADD COLUMN IF NOT EXISTS cover_v TEXT;

-- The name someone chose to be shown by (friends see it); '' = their Google name.
ALTER TABLE app_users ADD COLUMN IF NOT EXISTS display_name TEXT NOT NULL DEFAULT '';
-- The app's language as last used, for the pushes sent to them.
ALTER TABLE app_users ADD COLUMN IF NOT EXISTS lang TEXT NOT NULL DEFAULT 'he';
-- A name for a friend that only [owner_uid] sees ("Mom"); it beats the friend's own.
-- Who is in a shared book (kind 'shared'). Any member may add another, from
-- their friends or household; a member leaves on their own.
CREATE TABLE IF NOT EXISTS book_members (
    book_key   TEXT NOT NULL REFERENCES books(book_key),
    uid        TEXT NOT NULL,
    added_by   TEXT NOT NULL DEFAULT '',
    added_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (book_key, uid)
);
CREATE INDEX IF NOT EXISTS book_members_uid ON book_members (uid);
-- The avatar someone picked (0-18, the images both apps ship); NULL = the
-- default each app works out from the uid.
ALTER TABLE app_users ADD COLUMN IF NOT EXISTS avatar SMALLINT;
CREATE TABLE IF NOT EXISTS friend_aliases (
    owner_uid TEXT NOT NULL,
    uid       TEXT NOT NULL,
    alias     TEXT NOT NULL,
    PRIMARY KEY (owner_uid, uid)
);
-- Pop-ups both apps show at open (api.popups), written by the admin.
-- Shown from the start of start_day to the end of end_day, Israel time.
CREATE TABLE IF NOT EXISTS popups (
    id        BIGSERIAL PRIMARY KEY,
    title     TEXT NOT NULL DEFAULT '',
    body      TEXT NOT NULL,
    apps      TEXT[] NOT NULL,
    start_day DATE NOT NULL,
    end_day   DATE NOT NULL CHECK (end_day >= start_day)
);
-- A small animation above the text (webp or gif); NULL = none.
ALTER TABLE popups ADD COLUMN IF NOT EXISTS image BYTEA;

-- What was deleted or replaced, so POST /undo/{id} can put it back exactly
-- (same ids, same dates). Dropped after TRASH_DAYS (api.purge_trash).
CREATE TABLE IF NOT EXISTS trash (
    id         BIGSERIAL PRIMARY KEY,
    uid        TEXT NOT NULL,                  -- who did it: only they can undo it
    book_key   TEXT NOT NULL DEFAULT '',       -- they must still be in it; '' = no book
    kind       TEXT NOT NULL,
    data       JSONB NOT NULL,                 -- 'rows': [[table, row], ...]; other kinds: api.undo
    recipe_ids TEXT[] NOT NULL DEFAULT '{}',   -- recipes hidden here but still in Mealie
    deleted_at TIMESTAMPTZ NOT NULL DEFAULT now()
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


class HouseholdsUnavailable(Exception):
    """Firestore failed and this user's households were never seen before."""


def households(uid: str) -> list[accounts.Household]:
    """The user's households from Firestore, falling back to the last ones seen.

    Firestore shares one free daily quota with the to-do app and its notifier;
    when that runs out (429), the book must not lock everyone out until the
    reset. Membership changes rarely, so the last answer is a safe stand-in.
    """
    try:
        found = accounts.households_for(uid)
    except Exception as e:
        with db.get_conn() as conn:
            row = conn.execute("SELECT households FROM app_users WHERE uid = %s", (uid,)).fetchone()
        if not row or row["households"] is None:
            raise HouseholdsUnavailable(str(e)) from e
        return [accounts.Household(**h) for h in row["households"]]
    saved = json.dumps([dataclasses.asdict(h) for h in found])
    with db.get_conn() as conn:
        # Upsert: the very first call comes before touch_user has made the row.
        conn.execute("INSERT INTO app_users (uid, households) VALUES (%s, %s::jsonb) "
                     "ON CONFLICT (uid) DO UPDATE SET households = excluded.households "
                     "WHERE app_users.households IS DISTINCT FROM excluded.households", (uid, saved))
    return found


def books_for(user: accounts.User, households_: Optional[list] = None) -> list[dict]:
    """The books this user may open, ensuring each exists. Households first
    (oldest first); a personal book only when they are in no household."""
    hh = households(user.uid) if households_ is None else households_
    out = [{"key": household_key(h), "kind": "household", "title": h.name or "הבית"}
           for h in hh]
    if not out:
        out.append({"key": user_key(user.uid), "kind": "user",
                    "title": user.name or "הספר שלי"})
    for b in out:
        ensure_book(b["key"], b["kind"], b["title"])
    # Shared books after: a friend's copy still lands in the first, own book.
    return out + shared_books_of(user.uid)


def ensure_book(key: str, kind: str, title: str):
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO books (book_key, kind, title) VALUES (%s, %s, %s) "
            "ON CONFLICT (book_key) DO UPDATE SET title = excluded.title",
            (key, kind, title))


# ---------- shared books ----------

def create_shared(title: str, uid: str) -> str:
    key = f"shared:{secrets.token_hex(8)}"
    with db.get_conn() as conn:
        conn.execute("INSERT INTO books (book_key, kind, title) VALUES (%s, 'shared', %s)",
                     (key, title))
        conn.execute("INSERT INTO book_members (book_key, uid, added_by) VALUES (%s, %s, %s)",
                     (key, uid, uid))
    return key


def shared_books_of(uid: str) -> list[dict]:
    """The shared books uid is in, oldest first, each with its members."""
    with db.get_conn() as conn:
        rows = conn.execute(
            "SELECT b.book_key, b.title, m2.uid, u.avatar, "
            "  coalesce(nullif(u.display_name, ''), nullif(u.name, ''), u.email, '') AS name "
            "FROM book_members m JOIN books b ON b.book_key = m.book_key "
            "JOIN book_members m2 ON m2.book_key = m.book_key "
            "LEFT JOIN app_users u ON u.uid = m2.uid "
            "WHERE m.uid = %s ORDER BY b.created_at, b.book_key, m2.added_at", (uid,)).fetchall()
    out: dict[str, dict] = {}
    for r in rows:
        b = out.setdefault(r["book_key"], {"key": r["book_key"], "kind": "shared",
                                           "title": r["title"], "members": []})
        b["members"].append({"uid": r["uid"], "name": r["name"], "avatar": r["avatar"]})
    return list(out.values())


def add_member(book_key: str, uid: str, by: str):
    with db.get_conn() as conn:
        conn.execute("INSERT INTO book_members (book_key, uid, added_by) VALUES (%s, %s, %s) "
                     "ON CONFLICT DO NOTHING", (book_key, uid, by))


def remove_member(book_key: str, uid: str):
    """shortcut: the last one out leaves the book and its recipes in place, unseen;
    delete them here if empty shared books start to pile up."""
    with db.get_conn() as conn:
        conn.execute("DELETE FROM book_members WHERE book_key = %s AND uid = %s", (book_key, uid))


def rename_book(book_key: str, title: str):
    with db.get_conn() as conn:
        conn.execute("UPDATE books SET title = %s WHERE book_key = %s", (title, book_key))


# ---------- ownership ----------

def add_recipe(recipe_id: str, slug: str, book_key: str, uid: str = "",
               copied_from: Optional[str] = None):
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO book_recipes (recipe_id, slug, book_key, added_by_uid, copied_from) "
            "VALUES (%s, %s, %s, %s, %s) "
            "ON CONFLICT (recipe_id) DO UPDATE SET slug = excluded.slug",
            (recipe_id, slug, book_key, uid, copied_from))


def claim_copy(recipe_id: str, slug: str, book_key: str, uid: str, copied_from: str,
               sent_to: str):
    """A copy is a brand-new Mealie recipe, so this overwrites: an orphan
    adoption racing the copy must not keep it in the wrong book."""
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO book_recipes (recipe_id, slug, book_key, added_by_uid, copied_from, sent_to) "
            "VALUES (%s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (recipe_id) DO UPDATE SET slug = excluded.slug, "
            "  book_key = excluded.book_key, added_by_uid = excluded.added_by_uid, "
            "  copied_from = excluded.copied_from, sent_to = excluded.sent_to",
            (recipe_id, slug, book_key, uid, copied_from, sent_to))


def copies_of(recipe_id: str) -> list[dict]:
    """Copies sent from this recipe that still exist, oldest first."""
    with db.get_conn() as conn:
        return conn.execute(
            "SELECT recipe_id, sent_to, added_by_uid FROM book_recipes WHERE copied_from = %s "
            "ORDER BY added_at", (recipe_id,)).fetchall()


# ---------- comments ----------

def comments_on(recipe_ids: list[str]) -> list[dict]:
    """Oldest first, with the author's name."""
    if not recipe_ids:
        return []
    with db.get_conn() as conn:
        return conn.execute(
            "SELECT c.id, c.recipe_id, c.uid, c.body, c.kind, c.created_at, u.avatar, "
            "  coalesce(nullif(u.display_name, ''), nullif(u.name, ''), u.email, '') AS author "
            "FROM recipe_comments c LEFT JOIN app_users u ON u.uid = c.uid "
            "WHERE c.recipe_id = ANY(%s) ORDER BY c.created_at, c.id", (recipe_ids,)).fetchall()


def add_comment(recipe_id: str, uid: str, body: str, kind: str = "comment") -> int:
    with db.get_conn() as conn:
        return conn.execute(
            "INSERT INTO recipe_comments (recipe_id, uid, body, kind) VALUES (%s, %s, %s, %s) RETURNING id",
            (recipe_id, uid, body, kind)).fetchone()["id"]


def comment(comment_id: int) -> Optional[dict]:
    with db.get_conn() as conn:
        return conn.execute("SELECT * FROM recipe_comments WHERE id = %s", (comment_id,)).fetchone()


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


# ---------- undo ----------

TRASH_DAYS = 7


def to_trash(uid: str, book_key: str, parts: list[tuple], recipe_ids: list[str] = ()) -> int:
    """Deletes the rows each (table, where, params) names and keeps them for undo;
    returns the undo id. Parents before children: the first row is the one that
    must come back. Table names and conditions are this code's own, never input."""
    with db.get_conn() as conn:
        rows = [[table, r["j"]] for table, where, params in parts for r in conn.execute(
            f"SELECT to_jsonb(t) AS j FROM {table} t WHERE {where}", params).fetchall()]
        for table, where, params in reversed(parts):
            conn.execute(f"DELETE FROM {table} WHERE {where}", params)
        return _keep(conn, uid, book_key, "rows", rows, recipe_ids)


def keep_old(uid: str, book_key: str, kind: str, data) -> int:
    """The value a change is about to replace; returns the undo id."""
    with db.get_conn() as conn:
        return _keep(conn, uid, book_key, kind, data)


def _keep(conn, uid: str, book_key: str, kind: str, data, recipe_ids=()) -> int:
    return conn.execute(
        "INSERT INTO trash (uid, book_key, kind, data, recipe_ids) VALUES (%s, %s, %s, %s::jsonb, %s) "
        "RETURNING id", (uid, book_key, kind, json.dumps(data, ensure_ascii=False),
                         list(recipe_ids))).fetchone()["id"]


def trashed(trash_id: int) -> Optional[dict]:
    with db.get_conn() as conn:
        return conn.execute("SELECT * FROM trash WHERE id = %s", (trash_id,)).fetchone()


def drop_trash(trash_id: int):
    with db.get_conn() as conn:
        conn.execute("DELETE FROM trash WHERE id = %s", (trash_id,))


def restore_rows(trash_id: int) -> bool:
    """Puts deleted rows back as they were. False when they can't come back: undone
    already, or what they belonged to is gone."""
    try:
        with db.get_conn() as conn:
            t = conn.execute("DELETE FROM trash WHERE id = %s RETURNING data", (trash_id,)).fetchone()
            for i, (table, row) in enumerate(t["data"] if t else []):
                try:
                    with conn.transaction():
                        conn.execute(f"INSERT INTO {table} SELECT * FROM jsonb_populate_record("
                                     f"NULL::{table}, %s::jsonb) ON CONFLICT DO NOTHING",
                                     (json.dumps(row),))
                except ForeignKeyViolation:
                    if i == 0:
                        raise
                    # A cookbook comes back without a recipe deleted since.
            return t is not None
    except ForeignKeyViolation:
        return False


def keep_cover(uid: str, collection_id: int) -> int:
    with db.get_conn() as conn:
        row = conn.execute("SELECT book_key, jsonb_build_object('id', id, 'cover', cover, 'cover_v', cover_v) "
                           "AS j FROM collections WHERE id = %s", (collection_id,)).fetchone()
        return _keep(conn, uid, row["book_key"], "cover", row["j"])


def restore_cover(data: dict):
    with db.get_conn() as conn:
        conn.execute("UPDATE collections c SET cover = r.cover, cover_v = r.cover_v "
                     "FROM jsonb_populate_record(NULL::collections, %s::jsonb) r WHERE c.id = r.id",
                     (json.dumps(data),))


def trashed_recipe_ids() -> set[str]:
    """Deleted in the app, still in Mealie until the undo runs out."""
    with db.get_conn() as conn:
        return {r["id"] for r in conn.execute("SELECT unnest(recipe_ids) AS id FROM trash").fetchall()}


def owned_ids() -> set[str]:
    with db.get_conn() as conn:
        return {r["recipe_id"] for r in
                conn.execute("SELECT recipe_id FROM book_recipes "
                             "UNION SELECT unnest(recipe_ids) FROM trash").fetchall()}


def set_planned(recipe_id: str, on: bool, at: Optional[datetime] = None):
    """[at]: when it was first marked, for an undo; never in the future."""
    with db.get_conn() as conn:
        conn.execute("UPDATE book_recipes SET planned_at = "
                     "CASE WHEN %s THEN least(coalesce(%s::timestamptz, now()), now()) END "
                     "WHERE recipe_id = %s", (on, at, recipe_id))


def set_slug(recipe_id: str, slug: str):
    """Mealie re-slugs on rename; keep ours in step."""
    with db.get_conn() as conn:
        conn.execute("UPDATE book_recipes SET slug = %s WHERE recipe_id = %s",
                     (slug, recipe_id))


def remove_recipe(recipe_id: str):
    with db.get_conn() as conn:
        conn.execute("DELETE FROM book_recipes WHERE recipe_id = %s", (recipe_id,))


# ---------- the book's own cookbooks ----------

def collections_in(book_key: str) -> list[dict]:
    """Oldest first, each with its recipe count and the most recently added
    recipe (its photo is the cover)."""
    with db.get_conn() as conn:
        return conn.execute(
            "SELECT c.id, c.title, c.cover_v, count(cr.recipe_id) AS count, "
            "  (SELECT recipe_id FROM collection_recipes WHERE collection_id = c.id "
            "   ORDER BY added_at DESC LIMIT 1) AS cover_recipe "
            "FROM collections c LEFT JOIN collection_recipes cr ON cr.collection_id = c.id "
            "WHERE c.book_key = %s GROUP BY c.id ORDER BY c.created_at, c.id",
            (book_key,)).fetchall()


def collection(collection_id: int) -> Optional[dict]:
    with db.get_conn() as conn:
        # Not the cover's bytes: this runs on every cookbook call.
        return conn.execute("SELECT id, book_key, title, created_by, created_at, cover_v "
                            "FROM collections WHERE id = %s", (collection_id,)).fetchone()


def create_collection(book_key: str, title: str, uid: str) -> dict:
    with db.get_conn() as conn:
        return conn.execute(
            "INSERT INTO collections (book_key, title, created_by) VALUES (%s, %s, %s) "
            "RETURNING id, title", (book_key, title, uid)).fetchone()


def rename_collection(collection_id: int, title: str):
    with db.get_conn() as conn:
        conn.execute("UPDATE collections SET title = %s WHERE id = %s", (title, collection_id))


def set_cover(collection_id: int, webp: Optional[bytes]):
    """None goes back to the newest recipe's photo."""
    with db.get_conn() as conn:
        conn.execute("UPDATE collections SET cover = %s, cover_v = %s WHERE id = %s",
                     (webp, secrets.token_hex(4) if webp else None, collection_id))


def cover(collection_id: int) -> Optional[dict]:
    with db.get_conn() as conn:
        return conn.execute("SELECT cover, cover_v FROM collections WHERE id = %s",
                            (collection_id,)).fetchone()


def add_to_collection(collection_id: int, recipe_id: str):
    with db.get_conn() as conn:
        conn.execute("INSERT INTO collection_recipes (collection_id, recipe_id) VALUES (%s, %s) "
                     "ON CONFLICT DO NOTHING", (collection_id, recipe_id))


def collection_recipe_ids(collection_id: int) -> list[str]:
    """In the order they were added: a cookbook reads like one."""
    with db.get_conn() as conn:
        return [r["recipe_id"] for r in conn.execute(
            "SELECT recipe_id FROM collection_recipes WHERE collection_id = %s "
            "ORDER BY added_at, recipe_id", (collection_id,)).fetchall()]


def collections_of(recipe_id: str) -> list[int]:
    with db.get_conn() as conn:
        return [r["collection_id"] for r in conn.execute(
            "SELECT collection_id FROM collection_recipes WHERE recipe_id = %s "
            "ORDER BY collection_id", (recipe_id,)).fetchall()]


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

def touch_user(user: accounts.User, lang: str = "he") -> bool:
    """Records the visit and the app's language; returns whether the account is blocked."""
    with db.get_conn() as conn:
        return conn.execute(
            "INSERT INTO app_users (uid, email, name, lang) VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (uid) DO UPDATE SET email = excluded.email, "
            "  name = CASE WHEN excluded.name <> '' THEN excluded.name ELSE app_users.name END, "
            "  lang = excluded.lang, last_seen = now() RETURNING blocked",
            (user.uid, user.email, user.name, lang)).fetchone()["blocked"]


def shown_name(u: Optional[dict]) -> str:
    """The name someone chose, else their Google name, else their email."""
    if not u:
        return ""
    return u.get("display_name") or u.get("name") or u.get("email") or ""


def set_avatar(uid: str, avatar: Optional[int]):
    with db.get_conn() as conn:
        conn.execute("UPDATE app_users SET avatar = %s WHERE uid = %s", (avatar, uid))


def set_display_name(uid: str, name: str):
    with db.get_conn() as conn:
        conn.execute("UPDATE app_users SET display_name = %s WHERE uid = %s", (name, uid))


def aliases_of(owner_uid: str) -> dict[str, str]:
    with db.get_conn() as conn:
        rows = conn.execute("SELECT uid, alias FROM friend_aliases WHERE owner_uid = %s",
                            (owner_uid,)).fetchall()
    return {r["uid"]: r["alias"] for r in rows}


def set_alias(owner_uid: str, uid: str, alias: str):
    """'' takes the alias away."""
    with db.get_conn() as conn:
        if alias:
            conn.execute(
                "INSERT INTO friend_aliases (owner_uid, uid, alias) VALUES (%s, %s, %s) "
                "ON CONFLICT (owner_uid, uid) DO UPDATE SET alias = excluded.alias",
                (owner_uid, uid, alias))
        else:
            conn.execute("DELETE FROM friend_aliases WHERE owner_uid = %s AND uid = %s",
                         (owner_uid, uid))


def all_users() -> list[dict]:
    """For the admin screen: every account, newest visit first, with the books
    it reads (their recipe counts and this month's new recipes)."""
    with db.get_conn() as conn:
        users = conn.execute(
            "SELECT uid, email, name, first_seen, last_seen, blocked, households "
            "FROM app_users ORDER BY last_seen DESC").fetchall()
        counts = {r["book_key"]: r["n"] for r in conn.execute(
            "SELECT book_key, count(*) AS n FROM book_recipes GROUP BY book_key").fetchall()}
        made = {r["book_key"]: r["creates"] for r in conn.execute(
            "SELECT book_key, creates FROM book_usage WHERE month = %s", (_month(),)).fetchall()}
    for u in users:
        hh = [accounts.Household(**h) for h in (u.pop("households") or [])]
        keys = [(household_key(h), h.name or "הבית") for h in hh] or [(user_key(u["uid"]), "ספר אישי")]
        u["books"] = [{"title": t, "recipes": counts.get(k, 0), "createdThisMonth": made.get(k, 0)}
                      for k, t in keys]
    return users


def set_blocked(uid: str, blocked: bool) -> bool:
    """False when there is no such account."""
    with db.get_conn() as conn:
        return conn.execute("UPDATE app_users SET blocked = %s WHERE uid = %s RETURNING uid",
                            (blocked, uid)).fetchone() is not None


def user(uid: str) -> Optional[dict]:
    with db.get_conn() as conn:
        return conn.execute(
            "SELECT uid, email, name, display_name, lang, avatar FROM app_users WHERE uid = %s",
            (uid,)).fetchone()


# ---------- friends ----------

INVITE_DAYS = 7


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_invite(from_uid: str) -> tuple[str, datetime]:
    token = secrets.token_urlsafe(16)            # 128 bits
    with db.get_conn() as conn:
        row = conn.execute(
            "INSERT INTO friend_invites (token_hash, from_uid, expires_at) "
            "VALUES (%s, %s, now() + make_interval(days => %s)) RETURNING expires_at",
            (_hash(token), from_uid, INVITE_DAYS)).fetchone()
    return token, row["expires_at"]


def accept_invite(token: str, uid: str) -> Optional[str]:
    """Uses the invite once and makes the two friends. Returns the inviter's uid,
    or None for an unknown, used, expired or own invite (all look the same)."""
    with db.get_conn() as conn:
        # The UPDATE is the single-use check: two accepts can't both match.
        row = conn.execute(
            "UPDATE friend_invites SET used_by = %s, used_at = now() "
            "WHERE token_hash = %s AND used_by IS NULL AND expires_at > now() AND from_uid <> %s "
            "RETURNING from_uid", (uid, _hash(token), uid)).fetchone()
        if not row:
            return None
        a, b = sorted((uid, row["from_uid"]))
        conn.execute("INSERT INTO friendships (uid_a, uid_b) VALUES (%s, %s) "
                     "ON CONFLICT DO NOTHING", (a, b))
        # Being invited is what lets someone outside the households in (api.current).
        conn.execute("UPDATE app_users SET invited_by = %s WHERE uid = %s AND invited_by IS NULL",
                     (row["from_uid"], uid))
    return row["from_uid"]


def invite_from(token: str) -> Optional[str]:
    """Who made a still-usable invite, without using it up."""
    with db.get_conn() as conn:
        row = conn.execute("SELECT from_uid FROM friend_invites WHERE token_hash = %s "
                           "AND used_by IS NULL AND expires_at > now()", (_hash(token),)).fetchone()
    return row["from_uid"] if row else None


def household_mates(uid: str) -> set[str]:
    """Everyone sharing a household with uid (they share its book already)."""
    try:
        return {m for h in households(uid) for m in h.member_uids} - {uid}
    except HouseholdsUnavailable:
        return set()


def friends_of(uid: str) -> list[dict]:
    with db.get_conn() as conn:
        return conn.execute(
            "SELECT u.uid, u.name, u.email, u.display_name, u.avatar FROM friendships f "
            "JOIN app_users u ON u.uid = CASE WHEN f.uid_a = %s THEN f.uid_b ELSE f.uid_a END "
            "WHERE %s IN (f.uid_a, f.uid_b) ORDER BY f.created_at", (uid, uid)).fetchall()


def are_friends(x: str, y: str) -> bool:
    a, b = sorted((x, y))
    with db.get_conn() as conn:
        return conn.execute("SELECT 1 FROM friendships WHERE uid_a = %s AND uid_b = %s",
                            (a, b)).fetchone() is not None


def unfriend(x: str, y: str):
    a, b = sorted((x, y))
    with db.get_conn() as conn:
        conn.execute("DELETE FROM friendships WHERE uid_a = %s AND uid_b = %s", (a, b))


def befriend(uid: str, inviter: accounts.User):
    """A to-do list invite made them friends (api.friend_from_invite). The
    inviter may never have opened the recipe book: their row comes from Auth.
    Being invited lets uid into the recipe book, as a friend invite does."""
    a, b = sorted((uid, inviter.uid))
    with db.get_conn() as conn:
        conn.execute("INSERT INTO app_users (uid, email, name) VALUES (%s, %s, %s) "
                     "ON CONFLICT (uid) DO NOTHING", (inviter.uid, inviter.email, inviter.name))
        conn.execute("INSERT INTO friendships (uid_a, uid_b) VALUES (%s, %s) "
                     "ON CONFLICT DO NOTHING", (a, b))
        conn.execute("UPDATE app_users SET invited_by = %s WHERE uid = %s AND invited_by IS NULL",
                     (inviter.uid, uid))


_mirror_lock = threading.Lock()


def mirror_friends(*uids: str):
    """Copies each user's friendships to Firestore friends/{uid}.people, which
    the to-do app reads. Postgres stays the truth: a failure is logged, and
    the next change (or restart) writes the whole field again. On a thread, so
    a slow Firestore never holds up the request."""
    threading.Thread(target=_mirror, args=uids, daemon=True).start()


def _mirror(*uids: str):
    # One at a time: two changes racing could otherwise write an older list last.
    with _mirror_lock:
        for uid in uids:
            _mirror_one(uid)


def _mirror_one(uid: str):
    try:
        accounts.write_friends(uid, {f["uid"]: {"name": f["name"] or f["email"] or ""}
                                     for f in friends_of(uid)})
    except Exception as e:
        print(f"friends mirror for {uid} failed: {e}", flush=True)


def mirror_all_friends():
    """Startup backfill: everyone who used the app, so someone whose last
    friend was removed while Firestore was down gets their empty list too."""
    with db.get_conn() as conn:
        rows = conn.execute("SELECT uid FROM app_users").fetchall()
    _mirror(*(r["uid"] for r in rows))


# ---------- inbox ----------

def add_to_inbox(to_uid: str, from_uid: str, book_key: str, title: str,
                 recipe_ids: list[str], collection_id: Optional[int] = None, note: str = "") -> int:
    with db.get_conn() as conn:
        return conn.execute(
            "INSERT INTO inbox (to_uid, from_uid, book_key, title, recipe_ids, collection_id, note) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (to_uid, from_uid, book_key, title, recipe_ids, collection_id, note)).fetchone()["id"]


def inbox_for(uid: str) -> list[dict]:
    """Newest first, with the sender's name."""
    with db.get_conn() as conn:
        return conn.execute(
            "SELECT i.*, coalesce(nullif(u.display_name, ''), nullif(u.name, ''), u.email, '') AS from_name "
            "FROM inbox i LEFT JOIN app_users u ON u.uid = i.from_uid "
            "WHERE i.to_uid = %s ORDER BY i.created_at DESC, i.id DESC", (uid,)).fetchall()


def inbox_item(item_id: int) -> Optional[dict]:
    with db.get_conn() as conn:
        return conn.execute("SELECT * FROM inbox WHERE id = %s", (item_id,)).fetchone()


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
