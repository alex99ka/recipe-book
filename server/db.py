"""Supabase (hosted Postgres) storage — a Hebrew-translation cache, plus
small device state. Mealie is the recipe source of truth (title, ingredients,
steps, tags); this table only stores what Claude produced from it, so a
recipe never gets re-translated unless its content actually changed.

Connects directly over the Postgres wire protocol using psycopg — see
mealie_client.py's docstring and the architecture write-up for why this
server talks to Mealie's REST API but to Supabase's Postgres protocol
directly (Mealie's API is the product's UI/import surface; Supabase here is
just a database, with no public consumers of its own).
"""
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
    source_updated_at TEXT,         -- Mealie's updatedAt as of this translation, to detect staleness
    translated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS state (
    key TEXT PRIMARY KEY,
    value TEXT
);

-- ------------------------------------------------------------ receipts (קבלות)
-- Household receipts: the uploaded file(s), the fields typed or read off them,
-- and an optional link to one line of a bank/credit-card statement.
--
-- The files themselves live here as BYTEA rather than on a mounted volume, on
-- purpose. The cookbook PDFs that were copied into the container were wiped by
-- every rebuild, and a receipt is exactly the kind of thing whose absence is
-- only discovered when a warranty claim needs it. In the database they are
-- covered by whatever backs up Postgres and no `compose up --build` can touch
-- them; household volumes are a few hundred KB per receipt, not a media library.

CREATE TABLE IF NOT EXISTS receipt_categories (
    name TEXT PRIMARY KEY,
    sort_order INT NOT NULL DEFAULT 100,
    builtin BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE IF NOT EXISTS statements (
    id BIGSERIAL PRIMARY KEY,
    label TEXT NOT NULL DEFAULT '',
    filename TEXT NOT NULL DEFAULT '',
    imported_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS statement_lines (
    id BIGSERIAL PRIMARY KEY,
    statement_id BIGINT REFERENCES statements(id) ON DELETE CASCADE,
    charged_on DATE,
    amount NUMERIC(12,2),
    description TEXT NOT NULL DEFAULT '',
    -- Re-importing an overlapping export is the normal case, not an error: a
    -- card statement usually repeats the previous period's tail. Every line
    -- carries a fingerprint of date+amount+description, so a repeat import is
    -- a no-op instead of a pile of near-duplicates to pair against.
    fingerprint TEXT UNIQUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS receipts (
    id BIGSERIAL PRIMARY KEY,
    vendor TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT '',
    amount NUMERIC(12,2),
    purchased_on DATE,
    is_warranty BOOLEAN NOT NULL DEFAULT FALSE,
    warranty_until DATE,
    notes TEXT NOT NULL DEFAULT '',
    -- Everything readable that came out of the attached files, so a photograph
    -- of a receipt is searchable by its contents and not only by typed fields.
    extracted_text TEXT NOT NULL DEFAULT '',
    -- Pairing is optional by design: a receipt with no matching statement line
    -- is still a receipt worth keeping.
    statement_line_id BIGINT REFERENCES statement_lines(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS receipt_files (
    id BIGSERIAL PRIMARY KEY,
    receipt_id BIGINT NOT NULL REFERENCES receipts(id) ON DELETE CASCADE,
    filename TEXT NOT NULL DEFAULT '',
    media_type TEXT NOT NULL DEFAULT '',
    size_bytes INT NOT NULL DEFAULT 0,
    sha256 TEXT NOT NULL,
    data BYTEA NOT NULL,
    uploaded_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- The vendor's name in the other language, plus common spellings: a receipt
-- printed "IKEA" is one a person looks for as "איקאה", and the charge on the
-- statement says "איקאה נתניה". Literal matching alone finds none of these
-- from the other side. Added by ALTER rather than in the CREATE above so an
-- already-deployed receipts table picks it up on the next start.
ALTER TABLE receipts ADD COLUMN IF NOT EXISTS vendor_aliases TEXT NOT NULL DEFAULT '';

CREATE INDEX IF NOT EXISTS receipts_purchased_idx ON receipts (purchased_on DESC);
CREATE INDEX IF NOT EXISTS receipts_warranty_idx ON receipts (warranty_until)
    WHERE is_warranty;
CREATE INDEX IF NOT EXISTS receipt_files_receipt_idx ON receipt_files (receipt_id);
-- Duplicate detection looks a file up by its hash before saving it.
CREATE INDEX IF NOT EXISTS receipt_files_sha_idx ON receipt_files (sha256);
CREATE INDEX IF NOT EXISTS statement_lines_charged_idx ON statement_lines (charged_on DESC);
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


def get_state(key, default=None):
    with get_conn() as conn:
        row = conn.execute("SELECT value FROM state WHERE key = %s", (key,)).fetchone()
        return row["value"] if row else default


def get_states(keys: list[str]) -> dict:
    """Several state values in one round trip.

    The database lives in ap-northeast-1 while this server runs in Israel, so a
    round trip costs ~880ms. The device's request path touched state five times,
    which alone accounted for over four seconds of its fifteen-second timeout
    budget and kept the panel awake burning battery. Batching matters far more
    here than it would against a local database.
    """
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT key, value FROM state WHERE key = ANY(%s)", (keys,)
        ).fetchall()
    found = {r["key"]: r["value"] for r in rows}
    return {k: found.get(k) for k in keys}


def set_states(values: dict):
    """Write several state values in one round trip. See get_states."""
    if not values:
        return
    items = list(values.items())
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
            (key, str(value)),
        )
