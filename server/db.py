"""Supabase (hosted Postgres) storage for bilingual recipes and small device
state (current recipe pointer).

Connects directly over the Postgres wire protocol using the connection
string from the Supabase dashboard (Project Settings -> Database) - not the
Supabase REST/client SDK. This server is a single trusted backend, not a
public API consumer, so there's no need for PostgREST or Row Level Security
in front of it; a direct connection also means one fewer dependency and no
extra network hop per query.
"""
import os
from contextlib import contextmanager

from dotenv import load_dotenv
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

load_dotenv()

DATABASE_URL = os.environ["DATABASE_URL"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS recipes (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    title_he TEXT NOT NULL,
    title_en TEXT NOT NULL,
    servings TEXT,
    time_minutes TEXT,
    ingredients_he TEXT NOT NULL,   -- one item per line
    ingredients_en TEXT NOT NULL,   -- one item per line
    steps_he TEXT NOT NULL,         -- one step per line
    steps_en TEXT NOT NULL,         -- one step per line
    source_text TEXT,               -- raw pasted/OCR'd text this was extracted from, if any
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS state (
    key TEXT PRIMARY KEY,
    value TEXT
);
"""

# Opened lazily (on the FastAPI startup hook below) so importing this module -
# e.g. from render.py's standalone test - doesn't require a live DB connection.
pool = ConnectionPool(DATABASE_URL, min_size=1, max_size=4, open=False, kwargs={"row_factory": dict_row})


@contextmanager
def get_conn():
    # pool.connection() commits on a clean exit and rolls back on exception -
    # no manual conn.commit() needed.
    with pool.connection() as conn:
        yield conn


def init_db():
    pool.open(wait=True)
    with get_conn() as conn:
        conn.execute(SCHEMA)


def list_recipes():
    with get_conn() as conn:
        return conn.execute("SELECT * FROM recipes ORDER BY created_at DESC").fetchall()


def get_recipe(recipe_id: int):
    with get_conn() as conn:
        return conn.execute("SELECT * FROM recipes WHERE id = %s", (recipe_id,)).fetchone()


def create_recipe(
    title_he, title_en, servings, time_minutes,
    ingredients_he, ingredients_en, steps_he, steps_en,
    source_text=None,
):
    with get_conn() as conn:
        row = conn.execute(
            "INSERT INTO recipes "
            "(title_he, title_en, servings, time_minutes, ingredients_he, ingredients_en, "
            " steps_he, steps_en, source_text) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (title_he, title_en, servings, time_minutes, ingredients_he, ingredients_en,
             steps_he, steps_en, source_text),
        ).fetchone()
        return row["id"]


def update_recipe(
    recipe_id, title_he, title_en, servings, time_minutes,
    ingredients_he, ingredients_en, steps_he, steps_en,
):
    with get_conn() as conn:
        conn.execute(
            "UPDATE recipes SET title_he=%s, title_en=%s, servings=%s, time_minutes=%s, "
            "ingredients_he=%s, ingredients_en=%s, steps_he=%s, steps_en=%s WHERE id=%s",
            (title_he, title_en, servings, time_minutes, ingredients_he, ingredients_en,
             steps_he, steps_en, recipe_id),
        )


def delete_recipe(recipe_id):
    with get_conn() as conn:
        conn.execute("DELETE FROM recipes WHERE id = %s", (recipe_id,))


def get_state(key, default=None):
    with get_conn() as conn:
        row = conn.execute("SELECT value FROM state WHERE key = %s", (key,)).fetchone()
        return row["value"] if row else default


def set_state(key, value):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO state (key, value) VALUES (%s, %s) "
            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
            (key, str(value)),
        )
