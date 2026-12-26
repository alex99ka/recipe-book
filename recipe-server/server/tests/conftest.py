"""Test setup for the /api/v1 suite.

Runs against a real Postgres (TEST_DATABASE_URL, a throwaway database: every
test empties it), with Mealie, Firebase and Claude replaced by in-memory fakes.

    TEST_DATABASE_URL=postgresql://recipes:recipes@localhost:5432/recipes_test \
        python -m pytest tests -q
"""
import itertools
import os
import sys
import tempfile
import time
from pathlib import Path

import pytest

TEST_DB = os.environ.get("TEST_DATABASE_URL")
if not TEST_DB:
    pytest.skip("TEST_DATABASE_URL not set (needs a throwaway Postgres)", allow_module_level=True)

# Read at import time by db.py, mealie_client.py, ai.py and accounts.py.
os.environ["DATABASE_URL"] = TEST_DB
os.environ["MEALIE_URL"] = "http://mealie.invalid"
os.environ["MEALIE_API_TOKEN"] = "test"
os.environ["ANTHROPIC_API_KEY"] = "test"
os.environ["ADMIN_UIDS"] = "admin"
os.environ["TODO_APP_URL"] = "https://todo.example"
os.environ["PAGE_CACHE_DIR"] = tempfile.mkdtemp(prefix="pages-")
os.environ["MAX_CREATES_PER_BOOK_PER_MONTH"] = "3"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import requests  # noqa: E402

import accounts  # noqa: E402
import ai  # noqa: E402
import api  # noqa: E402
import app as web  # noqa: E402
import db  # noqa: E402
import mealie_client  # noqa: E402
import netguard  # noqa: E402


# ---------- fake Mealie ----------

class FakeMealie:
    def __init__(self):
        self.recipes: dict[str, dict] = {}       # slug -> recipe
        self._ids = itertools.count(1)
        self.images: dict[str, bytes] = {}

    def add(self, name, tags=(), cats=(), ingredients=("1 cup flour",), steps=("Mix.",)):
        rid = f"r{next(self._ids)}"
        slug = base = name.lower().replace(" ", "-")
        n = 0
        while slug in self.recipes:          # Mealie de-duplicates slugs the same way
            n += 1
            slug = f"{base}-{n}"
        self.recipes[slug] = {
            "id": rid, "slug": slug, "name": name,
            "tags": [{"name": t} for t in tags],
            "recipeCategory": [{"name": c} for c in cats],
            "recipeIngredient": [{"display": i} for i in ingredients],
            "recipeInstructions": [{"text": s} for s in steps],
            "recipeServings": 2, "totalTime": "10 minutes",
            "updatedAt": "2026-01-01T00:00:00", "createdAt": f"2026-01-01T00:00:{rid[1:]:0>2}",
            "image": None, "orgURL": "",
        }
        return self.recipes[slug]

    def _err(self, code):
        resp = requests.Response()
        resp.status_code = code
        return requests.HTTPError(response=resp)

    # the mealie_client functions the server uses
    def list_all_recipes(self, search=""):
        return sorted((dict(r) for r in self.recipes.values()),
                      key=lambda r: r["createdAt"], reverse=True)

    def get_recipe(self, slug):
        if slug not in self.recipes:
            raise self._err(404)
        return dict(self.recipes[slug])

    def create_from_url(self, url):
        return self.add(f"From {url.rsplit('/', 1)[-1]}")["slug"]

    def create_recipe(self, name):
        return self.add(name)["slug"]

    def fill_recipe(self, slug, ingredients, steps, servings="", total_time=""):
        r = self.recipes[slug]
        r["recipeIngredient"] = [{"display": i} for i in ingredients]
        r["recipeInstructions"] = [{"text": s} for s in steps]

    def duplicate_recipe(self, slug, name):
        src = self.recipes[slug]
        new = self.add(name)
        new.update({k: v for k, v in src.items() if k not in ("id", "slug", "name", "createdAt")})
        new["updatedAt"] = "2026-03-03T00:00:00"
        if src["id"] in self.images:
            self.images[new["id"]] = self.images[src["id"]]
        return new["slug"]

    def rename_recipe(self, slug, name):
        r = self.recipes.pop(slug)
        r["name"] = name
        r["slug"] = name.lower().replace(" ", "-")
        r["updatedAt"] = "2026-02-02T00:00:00"
        self.recipes[r["slug"]] = r
        return r["slug"]

    def set_organizers(self, slug, tags, categories):
        r = self.recipes[slug]
        r["tags"] = [{"name": t} for t in tags]
        r["recipeCategory"] = [{"name": c} for c in categories]

    def set_source_url(self, slug, url):
        self.recipes[slug]["orgURL"] = url

    def set_nutrition(self, slug, values):
        self.recipes[slug]["nutrition"] = {
            mealie_client.NUTRITION_KEYS[k]: str(round(v)) for k, v in values.items()}

    def delete_recipe(self, slug):
        if slug not in self.recipes:
            raise self._err(404)
        del self.recipes[slug]

    def set_recipe_image(self, slug, data, filename):
        r = self.recipes[slug]
        self.images[r["id"]] = data
        r["image"] = f"img{len(self.images)}"

    def delete_recipe_image(self, slug):
        r = self.recipes[slug]
        self.images.pop(r["id"], None)
        r["image"] = None

    def fetch_image(self, recipe_id, name="min-original.webp"):
        if recipe_id not in self.images:
            raise self._err(404)
        return self.images[recipe_id], "image/webp"


# ---------- fake Claude ----------

class _Obj:
    def __init__(self, **kw):
        self.__dict__.update(kw)

    def model_dump(self):
        return dict(self.__dict__)


def fake_translate(title, ingredients, steps, servings="", time_text=""):
    return _Obj(title_he=f"עב:{title}", ingredients_he=[f"עב:{i}" for i in ingredients],
                steps_he=[f"עב:{s}" for s in steps], servings_he="2 מנות", time_he="10 דקות")


# What the Russian and English calls cost, so a test can say "only once".
LANG_CALLS = []


def fake_translate_recipe(lang, title, ingredients, steps, servings="", time_text=""):
    LANG_CALLS.append(("recipe", lang, title))
    return _Obj(title=f"{lang}:{title}", ingredients=[f"{lang}:{i}" for i in ingredients],
                steps=[f"{lang}:{s}" for s in steps], servings=servings, time=f"{lang}:{time_text}")


def fake_translate_titles(lang, titles):
    LANG_CALLS.append(("titles", lang, len(titles)))
    return [f"{lang}:{t}" for t in titles]


def fake_translate_texts(lang, texts):
    LANG_CALLS.append(("texts", lang, len(texts)))
    return [f"{lang}:{t}" for t in texts]


def fake_parse(text):
    if "recipe" not in text.lower():
        return _Obj(title="", ingredients=[], steps=[], servings="", total_time="")
    return _Obj(title="Pasted Soup", ingredients=["water"], steps=["boil"],
                servings="2", total_time="")


def fake_grocery(lines):
    return _Obj(items=[_Obj(name=l, quantity="", category="other") for l in lines])


# ---------- fixtures ----------

USERS = {
    "tok-alex": accounts.User("alex", "alex@example.com", "Alex"),
    "tok-avital": accounts.User("avital", "avital@example.com", "Avital"),
    "tok-friend": accounts.User("friend", "friend@example.com", "Friend"),
    "tok-stranger": accounts.User("stranger", "s@example.com", "Stranger"),
    "tok-admin": accounts.User("admin", "admin@example.com", "Admin"),
}
HOME = accounts.Household("h1", "הבית", "2026-01-01T00:00:00+00:00", "alex", ["alex", "avital"])
FRIENDS_HOME = accounts.Household("h2", "Friends", "2026-01-02T00:00:00+00:00", "friend", ["friend"])
HOUSEHOLDS = {"alex": [HOME], "avital": [HOME], "friend": [FRIENDS_HOME]}
# The to-do app's Firestore, as far as the friends mirror and list invites go:
# friends/{uid}.people, and the invites and lists docs by id.
FIRESTORE = {"friends": {}, "invites": {}, "lists": {}}
# Accounts that exist in Firebase Auth but never opened the recipe book.
AUTH_ONLY = {"todo": accounts.User("todo", "todo@example.com", "Todo Only")}


@pytest.fixture(scope="session")
def mealie_fake():
    return FakeMealie()


@pytest.fixture(scope="session")
def client(mealie_fake):
    from fastapi.testclient import TestClient
    mp = pytest.MonkeyPatch()
    for name in ("list_all_recipes", "get_recipe", "create_from_url", "create_recipe",
                 "fill_recipe", "rename_recipe", "duplicate_recipe", "set_organizers", "set_source_url", "set_nutrition",
                 "delete_recipe", "set_recipe_image", "delete_recipe_image", "fetch_image"):
        mp.setattr(mealie_client, name, getattr(mealie_fake, name))

    def verify(token):
        if token not in USERS:
            raise accounts.AuthError("bad token")
        return USERS[token]

    mp.setattr(accounts, "verify_token", verify)
    mp.setattr(accounts, "households_for", lambda uid: list(HOUSEHOLDS.get(uid, [])))
    mp.setattr(accounts, "write_friends", lambda uid, people: FIRESTORE["friends"].__setitem__(uid, people))
    mp.setattr(accounts, "read_doc", lambda coll, doc_id: FIRESTORE[coll].get(doc_id))
    mp.setattr(accounts, "auth_user", lambda uid: AUTH_ONLY.get(uid))
    mp.setattr(ai, "translate_to_hebrew", fake_translate)
    mp.setattr(ai, "translate_recipe", fake_translate_recipe)
    mp.setattr(ai, "translate_titles", fake_translate_titles)
    mp.setattr(ai, "translate_texts", fake_translate_texts)
    mp.setattr(ai, "parse_recipe", fake_parse)
    mp.setattr(ai, "grocery_list", fake_grocery)
    mp.setattr(ai, "nutrition", lambda lines, servings: ai.Nutrition(
        calories=350, protein=12, carbs=40, fat=15, fiber=5, sugar=6, sodium=480))
    # No DNS in tests: the made-up hosts count as public, everything else is really checked.
    real_public = netguard.public_url
    mp.setattr(netguard, "public_url", lambda url: url.split("/")[2].endswith(
        (".example", "youtu.be", "youtube.com")) or real_public(url))
    mp.setattr(web, "_prerender_all", lambda: None)   # no Chromium in tests
    mp.setattr(web, "_ensure_photo", lambda slug: None)
    mp.setattr(web, "_autotag", lambda slug, owner="": None)
    with TestClient(web.app) as c:
        yield c
    mp.undo()


@pytest.fixture(autouse=True)
def clean(client, mealie_fake):
    with db.get_conn() as conn:
        conn.execute("TRUNCATE books, book_recipes, book_usage, app_users, translations, lang_translations, term_translations, friend_aliases, "
                     "prices, ratings, state, friend_invites, friendships, recipe_comments, push_tokens, popups, trash CASCADE")
    mealie_fake.recipes.clear()
    mealie_fake.images.clear()
    api.limiter.reset()
    for v in FIRESTORE.values():
        v.clear()
    api._translating_now.clear()
    api._lang_now.clear()
    api._titling.clear()
    api._terming.clear()
    LANG_CALLS.clear()
    web._bitmap_cache.clear()
    import books
    books._image_key = None
    yield


def auth(token, book=None):
    h = {"Authorization": f"Bearer {token}"}
    if book:
        h["X-Book"] = book
    return h


HOME_KEY = f"household:h1:{HOME.created_at}"
FRIENDS_KEY = f"household:h2:{FRIENDS_HOME.created_at}"


def wait_for(cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False
