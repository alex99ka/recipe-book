"""The /api/v1 contract: who gets in, book isolation, and what each route does."""
from urllib.parse import unquote

import api
import books
import db
import migrate_books
from conftest import FRIENDS_KEY, HOME_KEY, auth, wait_for


def own(mealie_fake, name, key=HOME_KEY, **kw):
    """A Mealie recipe owned by `key`."""
    r = mealie_fake.add(name, **kw)
    books.ensure_book(key, "household", "x")
    books.add_recipe(r["id"], r["slug"], key, "alex")
    return r


# ---------- authentication and the allowlist ----------

def test_no_token_is_401(client):
    r = client.get("/api/v1/me")
    assert r.status_code == 401 and r.json()["error"] == "unauthenticated"


def test_bad_token_is_401(client):
    assert client.get("/api/v1/me", headers=auth("forged")).status_code == 401


def test_anyone_signed_in_gets_a_book_of_their_own(client, mealie_fake):
    r = client.get("/api/v1/me", headers=auth("tok-stranger"))
    assert r.status_code == 200 and r.json()["book"] == "user:stranger"
    assert r.json()["createsPerMonth"] is not None          # the cap still holds
    own(mealie_fake, "Soup")                                 # the household's
    assert client.get("/api/v1/recipes", headers=auth("tok-stranger")).json() == []


def test_household_member_gets_household_book(client):
    r = client.get("/api/v1/me", headers=auth("tok-alex")).json()
    assert r["book"] == HOME_KEY
    assert [b["key"] for b in r["books"]] == [HOME_KEY]
    assert r["admin"] is False and r["createsPerMonth"] == 3


def test_household_members_share_a_book(client):
    a = client.get("/api/v1/me", headers=auth("tok-alex")).json()["book"]
    b = client.get("/api/v1/me", headers=auth("tok-avital")).json()["book"]
    assert a == b


def test_admin_without_household_gets_personal_book(client):
    r = client.get("/api/v1/me", headers=auth("tok-admin")).json()
    assert r["book"] == "user:admin" and r["admin"] is True and r["createsPerMonth"] is None


def test_x_book_cannot_select_someone_elses_book(client):
    r = client.get("/api/v1/me", headers=auth("tok-alex", FRIENDS_KEY)).json()
    assert r["book"] == HOME_KEY


# ---------- isolation ----------

def test_list_shows_only_own_book(client, mealie_fake):
    own(mealie_fake, "Ours")
    own(mealie_fake, "Theirs", FRIENDS_KEY)
    names = [x["name"] for x in client.get("/api/v1/recipes", headers=auth("tok-alex")).json()]
    assert names == ["Ours"]
    names = [x["name"] for x in client.get("/api/v1/recipes", headers=auth("tok-friend")).json()]
    assert names == ["Theirs"]


def test_other_books_recipe_is_404_on_every_route(client, mealie_fake):
    theirs = own(mealie_fake, "Theirs", FRIENDS_KEY)["id"]
    h = auth("tok-alex")
    calls = [
        client.get(f"/api/v1/recipes/{theirs}", headers=h),
        client.patch(f"/api/v1/recipes/{theirs}", json={"name": "Mine now"}, headers=h),
        client.delete(f"/api/v1/recipes/{theirs}", headers=h),
        client.put(f"/api/v1/recipes/{theirs}/rating", json={"stars": 1}, headers=h),
        client.get(f"/api/v1/recipes/{theirs}/prices", headers=h),
        client.put(f"/api/v1/recipes/{theirs}/prices", json=[], headers=h),
        client.post(f"/api/v1/recipes/{theirs}/shopping-list", json={}, headers=h),
        client.put(f"/api/v1/recipes/{theirs}/photo", headers=h,
                   files={"photo": ("a.jpg", b"x", "image/jpeg")}),
    ]
    assert [c.status_code for c in calls] == [404] * len(calls)
    assert "theirs" in mealie_fake.recipes            # untouched
    assert db.get_ratings() == {}


def test_unowned_recipe_is_invisible_without_orphan_home(client, mealie_fake):
    loose = mealie_fake.add("Loose")
    assert client.get("/api/v1/recipes", headers=auth("tok-alex")).json() == []
    assert client.get(f"/api/v1/recipes/{loose['id']}", headers=auth("tok-alex")).status_code == 404


def test_orphans_adopted_into_orphan_book(client, mealie_fake):
    books.ensure_book(HOME_KEY, "household", "הבית")
    db.set_state("orphan_book", HOME_KEY)
    mealie_fake.add("Added On LAN")
    assert [x["name"] for x in client.get("/api/v1/recipes", headers=auth("tok-avital")).json()] \
        == ["Added On LAN"]
    assert client.get("/api/v1/recipes", headers=auth("tok-friend")).json() == []


# ---------- reading ----------

def test_detail_translates_in_background(client, mealie_fake, monkeypatch):
    import threading

    import ai
    from conftest import fake_translate
    gate = threading.Event()

    def slow_translate(*a, **kw):        # a real translation takes about a minute
        gate.wait(5)
        return fake_translate(*a, **kw)

    monkeypatch.setattr(ai, "translate_to_hebrew", slow_translate)
    r = own(mealie_fake, "Soup", ingredients=["1 onion"], steps=["Cook."])
    h = auth("tok-alex")
    first = client.get(f"/api/v1/recipes/{r['id']}", headers=h).json()
    assert first["translated"] is False and first["ingredients"] == ["1 onion"]
    assert first["translating"] is True
    gate.set()
    assert wait_for(lambda: db.get_translation("soup") is not None)
    second = client.get(f"/api/v1/recipes/{r['id']}", headers=h).json()
    assert second["translated"] is True
    assert second["title"] == "עב:Soup"
    assert second["ingredients"] == ["עב:1 onion"] and second["steps"] == ["עב:Cook."]


def test_nutrition_comes_with_the_translation_and_again_after_an_edit(client, mealie_fake, monkeypatch):
    import ai
    calls = []
    monkeypatch.setattr(ai, "nutrition", lambda lines, servings: calls.append(lines) or ai.Nutrition(
        calories=350.4, protein=12, carbs=40, fat=15, fiber=5, sugar=6, sodium=480))
    r = own(mealie_fake, "Soup", ingredients=["1 onion"], steps=["Cook."])
    h = auth("tok-alex")
    assert client.get(f"/api/v1/recipes/{r['id']}", headers=h).json()["nutrition"] is None
    assert wait_for(lambda: client.get(f"/api/v1/recipes/{r['id']}", headers=h).json()["nutrition"])
    n = client.get(f"/api/v1/recipes/{r['id']}", headers=h).json()["nutrition"]
    assert n == {"calories": 350, "protein": 12, "carbs": 40, "fat": 15, "fiber": 5, "sugar": 6, "sodium": 480}
    assert calls == [["עב:1 onion"]]                   # from the Hebrew (metric) lines
    client.patch(f"/api/v1/recipes/{r['id']}", json={"ingredients": ["2 onions"]}, headers=h)
    client.get(f"/api/v1/recipes/{r['id']}", headers=h)       # the next open re-translates
    assert wait_for(lambda: len(calls) == 2)


def test_search_filter_and_cookbook(client, mealie_fake):
    own(mealie_fake, "Pad Thai", tags=["סדנת תאילנד"], cats=["עיקריות"])
    own(mealie_fake, "Toast", tags=["בוקר"])
    h = auth("tok-alex")
    assert [x["name"] for x in client.get("/api/v1/recipes?q=pad", headers=h).json()] == ["Pad Thai"]
    assert [x["name"] for x in client.get("/api/v1/recipes?tag=בוקר", headers=h).json()] == ["Toast"]
    assert [x["name"] for x in client.get("/api/v1/recipes?cookbook=thailand", headers=h).json()] \
        == ["Pad Thai"]
    books_ = {b["slug"]: b for b in client.get("/api/v1/cookbooks", headers=h).json()}
    assert books_["thailand"]["count"] == 1 and books_["internet"]["count"] == 1
    assert client.get("/api/v1/recipes?cookbook=nope", headers=h).status_code == 404


def test_hidden_tags_never_leave_the_server(client, mealie_fake):
    r = own(mealie_fake, "Tagged", tags=["אלכס", "trmnl", "חורף"])
    h = auth("tok-alex")
    assert client.get(f"/api/v1/recipes/{r['id']}", headers=h).json()["tags"] == ["חורף"]
    assert client.get("/api/v1/tags", headers=h).json()["tags"] == ["חורף"]


def test_slug_change_in_mealie_is_followed(client, mealie_fake):
    r = own(mealie_fake, "Old Name")
    mealie_fake.rename_recipe("old-name", "New Name")      # renamed in Mealie directly
    d = client.get(f"/api/v1/recipes/{r['id']}", headers=auth("tok-alex")).json()
    assert d["name"] == "New Name"
    assert books.owner_of(r["id"])["slug"] == "new-name"


def test_recipe_deleted_in_mealie_is_404_and_forgotten(client, mealie_fake):
    r = own(mealie_fake, "Gone")
    del mealie_fake.recipes["gone"]
    assert client.get(f"/api/v1/recipes/{r['id']}", headers=auth("tok-alex")).status_code == 404
    assert books.owner_of(r["id"]) is None


# ---------- creating ----------

def test_create_from_url_lands_in_callers_book(client, mealie_fake):
    r = client.post("/api/v1/recipes", json={"url": "https://site.example/stew"},
                    headers=auth("tok-avital"))
    assert r.status_code == 202
    rid = r.json()["id"]
    assert books.owner_of(rid)["book_key"] == HOME_KEY
    assert books.owner_of(rid)["added_by_uid"] == "avital"
    assert client.get(f"/api/v1/recipes/{rid}", headers=auth("tok-alex")).status_code == 200
    assert client.get(f"/api/v1/recipes/{rid}", headers=auth("tok-friend")).status_code == 404
    assert wait_for(lambda: db.get_translation("from-stew") is not None)


def test_create_from_video_uses_its_thumbnail(client, mealie_fake, monkeypatch):
    import video

    class Resp:
        content, headers = b"jpegbytes", {"Content-Type": "image/jpeg"}

        def raise_for_status(self):
            pass

    meta = {"url": "https://www.youtube.com/watch?v=x", "thumbnail": "https://i.ytimg.com/x.jpg"}
    monkeypatch.setattr(video, "gather_text", lambda url: ("recipe: boil water " * 20, meta))
    monkeypatch.setattr(video.requests, "get", lambda *a, **k: Resp())
    r = client.post("/api/v1/recipes", json={"url": "https://youtu.be/x"}, headers=auth("tok-alex"))
    assert r.status_code == 202
    assert mealie_fake.images[r.json()["id"]] == b"jpegbytes"


def test_create_from_text(client):
    r = client.post("/api/v1/recipes", json={"text": "my recipe: boil water"},
                    headers=auth("tok-alex"))
    assert r.status_code == 202


def test_create_rejects_non_recipe_and_bad_input(client):
    h = auth("tok-alex")
    assert client.post("/api/v1/recipes", json={"text": "hello"}, headers=h).json()["error"] \
        == "no_recipe"
    assert client.post("/api/v1/recipes", json={}, headers=h).status_code == 422
    assert client.post("/api/v1/recipes", json={"url": "file:///etc/passwd"},
                       headers=h).json()["error"] == "bad_url"
    # The server's own LAN pages and the home network, through the import.
    for url in ("http://localhost:8000/recipe/x", "http://192.168.1.1/"):
        assert client.post("/api/v1/recipes", json={"url": url}, headers=h).json()["error"] == "bad_url"


def test_monthly_cap_per_book_and_admin_exempt(client):
    h = auth("tok-alex")
    for _ in range(3):
        assert client.post("/api/v1/recipes", json={"text": "recipe"}, headers=h).status_code == 202
    r = client.post("/api/v1/recipes", json={"text": "recipe"}, headers=auth("tok-avital"))
    assert r.status_code == 429 and r.json()["error"] == "monthly_cap"   # same book
    assert client.post("/api/v1/recipes", json={"text": "recipe"},
                       headers=auth("tok-friend")).status_code == 202     # other book
    for _ in range(4):
        assert client.post("/api/v1/recipes", json={"text": "recipe"},
                           headers=auth("tok-admin")).status_code == 202


def test_create_rate_limit(client, monkeypatch):
    import api
    monkeypatch.setitem(api.LIMITS, "create", (2, 3600))
    h = auth("tok-admin")
    codes = [client.post("/api/v1/recipes", json={"text": "recipe"}, headers=h).status_code
             for _ in range(3)]
    assert codes == [202, 202, 429]


def test_upload_rejects_wrong_type_and_size(client, monkeypatch):
    import api
    h = auth("tok-alex")
    r = client.post("/api/v1/recipes/upload", headers=h,
                    files={"source": ("a.txt", b"hi", "text/plain")})
    assert r.status_code == 415
    monkeypatch.setattr(api, "MAX_UPLOAD", 10)
    r = client.post("/api/v1/recipes/upload", headers=h,
                    files={"source": ("a.jpg", b"x" * 11, "image/jpeg")})
    assert r.status_code == 413


# ---------- changing ----------

def test_rename_keeps_ownership_and_drops_stale_translation(client, mealie_fake):
    r = own(mealie_fake, "Cake")
    db.upsert_translation("cake", "עוגה", "", "", "", "", "2026-01-01T00:00:00")
    d = client.patch(f"/api/v1/recipes/{r['id']}", json={"name": "Chocolate Cake"},
                     headers=auth("tok-alex")).json()
    assert d["name"] == "Chocolate Cake"
    assert books.owner_of(r["id"])["slug"] == "chocolate-cake"
    assert db.get_translation("cake") is None


def test_patch_tags_keeps_hidden_and_source_book(client, mealie_fake):
    r = own(mealie_fake, "Curry", tags=["אלכס", "סדנת תאילנד", "old"])
    client.patch(f"/api/v1/recipes/{r['id']}", json={"tags": ["new", "trmnl"],
                                                     "categories": ["עיקריות"]},
                 headers=auth("tok-alex"))
    names = {t["name"] for t in mealie_fake.recipes["curry"]["tags"]}
    assert names == {"new", "סדנת תאילנד", "אלכס"}


def test_patch_ingredients_and_steps_rewrite_the_body(client, mealie_fake):
    r = own(mealie_fake, "Soup", ingredients=("1 onion", "2 carrots"), steps=("Chop.", "Boil."))
    db.upsert_translation("soup", "מרק", "", "", "", "", "x")
    d = client.patch(f"/api/v1/recipes/{r['id']}", json={"ingredients": ["1 onion", " ", "salt"]},
                     headers=auth("tok-alex")).json()
    assert d["sourceIngredients"] == ["1 onion", "salt"]
    assert d["sourceSteps"] == ["Chop.", "Boil."]          # untouched when not sent
    assert db.get_translation("soup") is None
    client.patch(f"/api/v1/recipes/{r['id']}", json={"steps": ["Cook."]}, headers=auth("tok-alex"))
    assert mealie_fake.recipes["soup"]["recipeInstructions"] == [{"text": "Cook."}]
    assert [i["display"] for i in mealie_fake.recipes["soup"]["recipeIngredient"]] == ["1 onion", "salt"]


def test_delete_removes_everywhere(client, mealie_fake):
    r = own(mealie_fake, "Bye")
    db.upsert_translation("bye", "ביי", "", "", "", "", "x")
    assert client.delete(f"/api/v1/recipes/{r['id']}", headers=auth("tok-avital")).status_code == 200
    with db.get_conn() as conn:
        conn.execute("UPDATE trash SET deleted_at = now() - interval '8 days'")
    api.purge_trash()                              # the undo has run out
    assert "bye" not in mealie_fake.recipes
    assert books.owner_of(r["id"]) is None and db.get_translation("bye") is None


def test_rating_and_prices(client, mealie_fake):
    r = own(mealie_fake, "Rice", ingredients=["1 cup rice", "salt"])
    h = auth("tok-alex")
    assert client.put(f"/api/v1/recipes/{r['id']}/rating", json={"stars": 4.5},
                      headers=h).json() == {"rating": 4.5}
    assert client.put(f"/api/v1/recipes/{r['id']}/rating", json={"stars": 4.3},
                      headers=h).status_code == 422
    assert client.put(f"/api/v1/recipes/{r['id']}/rating", json={"stars": None},
                      headers=h).json() == {"rating": None}
    p = client.put(f"/api/v1/recipes/{r['id']}/prices", headers=h,
                   json=[{"line": "1 cup rice", "price": "₪4.5"}, {"line": "salt", "price": ""}]
                   ).json()
    assert [x["price"] for x in p["prices"]] == [4.5, None]


def test_photo_upload_and_signed_image(client, mealie_fake):
    r = own(mealie_fake, "Pie")
    h = auth("tok-alex")
    up = client.put(f"/api/v1/recipes/{r['id']}/photo", headers=h,
                    files={"photo": ("p.jpg", b"JPEGDATA", "image/jpeg")})
    url = up.json()["image"]
    assert url.startswith("/api/v1/images/")
    got = client.get(url)                                   # no bearer needed
    assert got.status_code == 200 and got.content == b"JPEGDATA"
    tampered = url.replace("sig=", "sig=0")
    assert client.get(tampered).status_code == 404
    assert client.get(f"/api/v1/images/{r['id']}?v=img1").status_code == 404


def test_shopping_list_link(client, mealie_fake):
    r = own(mealie_fake, "Salad", ingredients=["2 tomatoes"])
    out = client.post(f"/api/v1/recipes/{r['id']}/shopping-list", json={"lines": ["4 tomatoes"]},
                      headers=auth("tok-alex")).json()
    assert out["url"].startswith("https://todo.example/import#")
    assert "4 tomatoes" in unquote(out["url"])
    assert f'"recipeUrl": "https://alex-recipe-book.web.app/recipe/{r["id"]}"' in unquote(out["url"])



def test_want_to_make_this_week(client, mealie_fake, monkeypatch):
    import app as web
    monkeypatch.setattr(web, "_select", lambda slug: None)
    r = own(mealie_fake, "Salad", ingredients=["2 tomatoes"])
    h = auth("tok-alex")
    planned = lambda: client.get(f"/api/v1/recipes/{r['id']}", headers=h).json()["plannedAt"]
    assert planned() is None
    assert client.put(f"/api/v1/recipes/{r['id']}/plan", headers=h).status_code == 204
    assert planned() and client.get("/api/v1/recipes", headers=h).json()[0]["plannedAt"]
    # someone else's book can't mark it
    assert client.put(f"/api/v1/recipes/{r['id']}/plan", headers=auth("tok-friend")).status_code == 404
    # "made it" clears it; so does showing it on the panel
    assert client.delete(f"/api/v1/recipes/{r['id']}/plan", headers=h).status_code == 204
    assert planned() is None
    client.post(f"/api/v1/recipes/{r['id']}/shopping-list", json={"lines": ["2 tomatoes"]}, headers=h)
    assert planned(), "shopping for it marks it"
    db.set_state("orphan_book", HOME_KEY)
    assert client.post(f"/api/v1/recipes/{r['id']}/show", headers=h).status_code == 204
    assert planned() is None
    # a week later it has lapsed
    client.put(f"/api/v1/recipes/{r['id']}/plan", headers=h)
    with db.get_conn() as conn:
        conn.execute("UPDATE book_recipes SET planned_at = now() - interval '8 days'")
    assert planned() is None


# ---------- the public edge ----------

def test_funnel_requests_only_reach_the_api(client):
    proxied = {"X-Forwarded-For": "203.0.113.9"}
    assert client.get("/settings", headers=proxied).status_code == 404
    assert client.get("/device/battery?battery_mv=4000", headers=proxied).status_code == 404
    assert client.get("/device/battery?battery_mv=4000",
                      headers={"Tailscale-Funnel-Request": "?1"}).status_code == 404
    assert client.get("/api/v1/health", headers=proxied).status_code == 200


def test_a_listed_panel_reaches_its_routes_over_funnel(client, monkeypatch):
    monkeypatch.setenv("FUNNEL_PANELS", "f-0123456789abcdef")
    funnel = {"Tailscale-Funnel-Request": "?1"}
    assert client.get("/device/wake?panel=f-0123456789abcdef&cause=load",
                      headers=funnel).status_code == 200
    assert client.get("/device/wake?panel=friend&cause=load", headers=funnel).status_code == 404
    assert client.get("/device/wake?cause=load", headers=funnel).status_code == 404
    assert client.get("/settings?panel=f-0123456789abcdef", headers=funnel).status_code == 404


def test_from_outside_the_lan_only_another_panels_routes(client, monkeypatch):
    import api
    from types import SimpleNamespace
    seen = {"host": "100.101.102.103"}
    monkeypatch.setattr(api, "_outside_lan", lambda request: api.ipaddress.ip_address(
        seen["host"]) not in api.HOME_LAN)
    assert client.get("/settings").status_code == 404
    assert client.get("/device/wake?cause=load").status_code == 404        # the home panel's
    assert client.get("/device/wake?panel=friend&cause=load").status_code == 200
    assert client.get("/api/v1/health").status_code == 200
    seen["host"] = "192.168.1.57"
    assert client.get("/device/wake?cause=timer").status_code == 200
    # the real check on addresses
    req = lambda host: SimpleNamespace(client=SimpleNamespace(host=host))
    monkeypatch.undo()
    assert api._outside_lan(req("172.22.0.1")) and api._outside_lan(req("100.64.0.9"))
    assert not api._outside_lan(req("192.168.1.20")) and not api._outside_lan(req("127.0.0.1"))
    assert not api._outside_lan(req("testclient"))


def test_lan_requests_still_reach_device_routes(client):
    assert client.get("/device/battery?battery_mv=4000").status_code == 204


def test_a_panel_updates_itself_from_its_own_folder(client, tmp_path, monkeypatch):
    import api
    import json as _json
    monkeypatch.setattr(api, "FIRMWARE_DIR", tmp_path)
    (tmp_path / "friend").mkdir()
    (tmp_path / "friend" / "manifest.json").write_text(_json.dumps({"name": "x", "version": "3"}))
    (tmp_path / "friend" / "firmware.bin").write_bytes(b"BIN")
    wake = lambda q: client.get(f"/device/wake?v=2&cause=load&{q}").text
    assert client.get("/device/wake?v=2&cause=timer&panel=friend&fw=2&battery_mv=4000").text != "update"  # buttons only
    assert wake("panel=friend&fw=2&battery_mv=4000") == "update"
    assert wake("panel=friend&fw=2&battery_mv=0") == "update"          # no battery reading
    assert wake("panel=friend&fw=3&battery_mv=4000") != "update"       # already on it
    assert wake("panel=friend&fw=2&battery_mv=3500") != "update"       # too flat to flash
    assert wake("panel=friend&battery_mv=4000") != "update"            # too old to know "update"
    assert wake("fw=2&battery_mv=4000") != "update"                    # the home panel has none
    assert client.get("/device/firmware.json?panel=friend").json()["version"] == "3"
    assert client.get("/device/firmware.bin?panel=friend").content == b"BIN"
    assert client.get("/device/firmware.bin").status_code == 404


def test_cors_allows_app_origins_only(client):
    ok = client.options("/api/v1/me", headers={
        "Origin": "https://localhost", "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "authorization,x-book"})
    assert ok.headers.get("access-control-allow-origin") == "https://localhost"
    bad = client.options("/api/v1/me", headers={
        "Origin": "https://evil.example", "Access-Control-Request-Method": "GET"})
    assert "access-control-allow-origin" not in bad.headers


def test_covers_need_signature(client, tmp_path, monkeypatch):
    import api
    b = next(x for x in api.cookbooks.COOKBOOKS if x["cover"])
    monkeypatch.setattr(api, "COVERS_DIR", tmp_path)
    (tmp_path / b["cover"].rsplit("/", 1)[-1]).write_bytes(b"JPEG")
    (tmp_path.parent / "secret.txt").write_text("no")
    good = api._cover(b)
    assert client.get(good).status_code == 200
    assert client.get(good.split("?")[0]).status_code == 404
    assert client.get("/api/v1/covers/..%2Fsecret.txt?sig=x").status_code == 404
    sig = api.books.image_sig("cover", "../secret.txt")
    assert client.get(f"/api/v1/covers/..%2Fsecret.txt?sig={sig}").status_code == 404


# ---------- migration ----------

def test_migration_assigns_everything_and_sets_orphan_home(client, mealie_fake, capsys):
    mealie_fake.add("One")
    mealie_fake.add("Two")
    assert migrate_books.main(["--uid", "alex"]) == 0          # dry run writes nothing
    assert books.owned_ids() == set()
    assert migrate_books.main(["--uid", "alex", "--apply"]) == 0
    assert len(books.recipes_in(HOME_KEY)) == 2
    assert db.get_state("orphan_book") == HOME_KEY
    assert migrate_books.main(["--uid", "alex", "--apply"]) == 0   # idempotent
    assert len(books.recipes_in(HOME_KEY)) == 2
    assert migrate_books.main(["--uid", "stranger"]) == 2


def test_reused_slug_is_not_mistaken_for_the_old_recipe(client, mealie_fake):
    old = own(mealie_fake, "Stew")
    del mealie_fake.recipes["stew"]                       # deleted in Mealie
    newer = own(mealie_fake, "Stew", FRIENDS_KEY)         # same slug, another recipe
    assert client.get(f"/api/v1/recipes/{old['id']}", headers=auth("tok-alex")).status_code == 404
    assert client.get(f"/api/v1/recipes/{newer['id']}", headers=auth("tok-friend")).status_code == 200


def test_upload_photo_of_recipe_with_dish_photo(client, mealie_fake, monkeypatch):
    import ai
    from conftest import fake_parse
    monkeypatch.setattr(ai, "parse_recipe_image", lambda data, ctype: fake_parse("recipe"))
    r = client.post("/api/v1/recipes/upload", headers=auth("tok-alex"),
                    files={"source": ("card.jpg", b"IMG", "image/jpeg"),
                           "photo": ("dish.jpg", b"DISH", "image/jpeg")})
    assert r.status_code == 202
    rid = r.json()["id"]
    assert books.owner_of(rid)["book_key"] == HOME_KEY
    assert mealie_fake.images[rid] == b"DISH"


# ---------- the book's own cookbooks ----------

def new_collection(client, title, token="tok-alex"):
    r = client.post("/api/v1/collections", json={"title": title}, headers=auth(token))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_collections_group_recipes_and_a_recipe_can_be_in_several(client, mealie_fake):
    h = auth("tok-alex")
    soup, stew = own(mealie_fake, "Soup")["id"], own(mealie_fake, "Stew")["id"]
    winter, quick = new_collection(client, "  חורף  "), new_collection(client, "מהיר")
    for cid, rid in [(winter, stew), (winter, soup), (quick, soup)]:
        assert client.put(f"/api/v1/collections/{cid}/recipes/{rid}", headers=h).status_code == 204
    # adding twice is harmless
    assert client.put(f"/api/v1/collections/{winter}/recipes/{soup}", headers=h).status_code == 204

    listed = {c["title"]: c["count"] for c in client.get("/api/v1/collections", headers=h).json()}
    assert listed == {"חורף": 2, "מהיר": 1}          # title trimmed
    assert client.get(f"/api/v1/recipes/{soup}", headers=h).json()["collections"] == [winter, quick]
    # a cookbook reads in the order recipes were added
    assert [x["name"] for x in client.get(f"/api/v1/recipes?collection={winter}", headers=h).json()] \
        == ["Stew", "Soup"]
    # the household shares them
    assert {c["id"] for c in client.get("/api/v1/collections", headers=auth("tok-avital")).json()} \
        == {winter, quick}

    assert client.delete(f"/api/v1/collections/{winter}/recipes/{stew}", headers=h).status_code == 200
    assert client.patch(f"/api/v1/collections/{winter}", json={"title": "חורף קר"},
                        headers=h).json()["title"] == "חורף קר"
    assert client.delete(f"/api/v1/collections/{quick}", headers=h).status_code == 200
    assert [c["title"] for c in client.get("/api/v1/collections", headers=h).json()] == ["חורף קר"]
    assert client.get(f"/api/v1/recipes/{soup}", headers=h).status_code == 200   # recipe stays


def test_other_books_collections_are_404_on_every_route(client, mealie_fake):
    mine, theirs_recipe = own(mealie_fake, "Mine")["id"], own(mealie_fake, "Theirs", FRIENDS_KEY)["id"]
    theirs = new_collection(client, "Theirs", "tok-friend")
    ours = new_collection(client, "Ours")
    h = auth("tok-alex")
    calls = [
        client.get(f"/api/v1/recipes?collection={theirs}", headers=h),
        client.patch(f"/api/v1/collections/{theirs}", json={"title": "x"}, headers=h),
        client.delete(f"/api/v1/collections/{theirs}", headers=h),
        client.put(f"/api/v1/collections/{theirs}/recipes/{mine}", headers=h),
        client.delete(f"/api/v1/collections/{theirs}/recipes/{theirs_recipe}", headers=h),
        client.put(f"/api/v1/collections/{ours}/recipes/{theirs_recipe}", headers=h),
        client.get("/api/v1/recipes?collection=abc", headers=h),
    ]
    assert [c.status_code for c in calls] == [404] * len(calls)
    assert [c["title"] for c in client.get("/api/v1/collections", headers=h).json()] == ["Ours"]
    assert books.collection(theirs)["title"] == "Theirs"            # untouched
    assert books.collection_recipe_ids(ours) == []


def test_new_recipe_goes_into_cookbooks_and_bad_ids_create_nothing(client, mealie_fake):
    h = auth("tok-alex")
    cid = new_collection(client, "Dinners")
    r = client.post("/api/v1/recipes", json={"text": "recipe", "collections": [cid, cid]}, headers=h)
    assert r.status_code == 202
    first = r.json()["id"]
    assert books.collection_recipe_ids(cid) == [first]

    theirs = new_collection(client, "Theirs", "tok-friend")
    before = books.creates_this_month(HOME_KEY)
    r = client.post("/api/v1/recipes", json={"text": "recipe", "collections": [theirs]}, headers=h)
    assert r.status_code == 404
    assert books.creates_this_month(HOME_KEY) == before                # not counted
    r = client.post("/api/v1/recipes/upload", headers=h, data={"collections": f"{cid},x"},
                    files={"source": ("r.jpg", b"img", "image/jpeg")})
    assert r.status_code == 404 and books.collection_recipe_ids(cid) == [first]


def test_deleting_a_recipe_takes_it_out_of_every_cookbook(client, mealie_fake):
    rid = own(mealie_fake, "Gone")["id"]
    cid = new_collection(client, "Box")
    client.put(f"/api/v1/collections/{cid}/recipes/{rid}", headers=auth("tok-alex"))
    assert client.delete(f"/api/v1/recipes/{rid}", headers=auth("tok-alex")).status_code == 200
    assert books.collection_recipe_ids(cid) == []


def test_cookbook_titles_are_checked(client):
    h = auth("tok-alex")
    for bad in ["", "   ", "x" * 81]:
        r = client.post("/api/v1/collections", json={"title": bad}, headers=h)
        assert r.status_code == 422 and r.json()["error"] == "bad_title"


# ---------- friends, sending and the inbox ----------

def invite(client, token="tok-alex"):
    r = client.post("/api/v1/friends/invites", headers=auth(token))
    assert r.status_code == 201
    return r.json()["url"].rsplit("/", 1)[-1]


def befriend(client, a="tok-alex", b="tok-friend"):
    client.get("/api/v1/me", headers=auth(b))         # b has used the app before
    assert client.post(f"/api/v1/friends/invites/{invite(client, a)}/accept",
                       headers=auth(b)).status_code == 200


def test_invite_lets_a_stranger_in_once(client):
    token = invite(client)
    r = client.post(f"/api/v1/friends/invites/{token}/accept", headers=auth("tok-stranger"))
    assert r.status_code == 200 and r.json() == {"uid": "alex", "name": "Alex"}
    assert client.get("/api/v1/me", headers=auth("tok-stranger")).json()["book"] == "user:stranger"
    assert client.get("/api/v1/friends", headers=auth("tok-alex")).json() == \
        [{"uid": "stranger", "name": "Stranger", "chosen": "Stranger", "alias": "", "avatar": None}]
    assert client.get("/api/v1/friends", headers=auth("tok-stranger")).json() == \
        [{"uid": "alex", "name": "Alex", "chosen": "Alex", "alias": "", "avatar": None}]
    # single use, and nobody else can ride on it
    again = client.post(f"/api/v1/friends/invites/{token}/accept", headers=auth("tok-avital"))
    assert again.status_code == 404 and again.json()["error"] == "invite_invalid"
    # only the hash is stored
    with db.get_conn() as conn:
        assert conn.execute("SELECT count(*) AS n FROM friend_invites WHERE token_hash = %s",
                            (token,)).fetchone()["n"] == 0


def test_expired_unknown_and_own_invites_are_refused(client):
    token = invite(client)
    with db.get_conn() as conn:
        conn.execute("UPDATE friend_invites SET expires_at = now() - interval '1 second'")
    for tok, who in [(token, "tok-friend"), ("made-up", "tok-friend"), (invite(client), "tok-alex")]:
        assert client.post(f"/api/v1/friends/invites/{tok}/accept", headers=auth(who)).status_code == 404
    assert client.get("/api/v1/friends", headers=auth("tok-alex")).json() == []
    assert client.post("/api/v1/friends/invites/x/accept").status_code == 401


def test_sending_a_recipe_copies_it_with_its_hebrew_and_prices(client, mealie_fake, monkeypatch):
    import ai
    src = own(mealie_fake, "Soup", ingredients=["1 onion"], steps=["Cook."])
    db.upsert_translation("soup", "מרק", "בצל 1", "לבשל.", "2", "10", src["updatedAt"])
    db.set_prices(src["id"], [{"line": "בצל 1", "price": 2.5}])
    mealie_fake.images[src["id"]] = b"photo"
    befriend(client)
    h = auth("tok-alex")
    assert client.post(f"/api/v1/recipes/{src['id']}/send", json={"to": "friend"},
                       headers=h).status_code == 201

    def no_claude(*a, **kw):
        raise AssertionError("the copy must not be translated again")
    monkeypatch.setattr(ai, "translate_to_hebrew", no_claude)
    fh = auth("tok-friend")
    [item] = client.get("/api/v1/inbox", headers=fh).json()
    assert item["from"] == "Alex" and item["title"] == "מרק" and item["count"] == 1
    assert client.get("/api/v1/me", headers=fh).json()["inbox"] == 1
    copy = client.get(f"/api/v1/recipes/{item['recipeId']}", headers=fh).json()
    assert copy["title"] == "מרק" and copy["translated"] and copy["copiedFrom"] == src["id"]
    assert copy["book"] == FRIENDS_KEY and copy["cost"]["total"] == 2.5
    assert mealie_fake.images[copy["id"]] == b"photo"
    # the friend's copy is theirs alone: the sender can't open it
    assert client.get(f"/api/v1/recipes/{copy['id']}", headers=h).status_code == 404

    assert client.post(f"/api/v1/inbox/{item['id']}/keep", headers=fh).status_code == 200
    assert client.get("/api/v1/inbox", headers=fh).json() == []
    assert client.get(f"/api/v1/recipes/{copy['id']}", headers=fh).status_code == 200


def test_only_friends_and_only_own_recipes_can_be_sent(client, mealie_fake):
    mine, theirs = own(mealie_fake, "Mine")["id"], own(mealie_fake, "Theirs", FRIENDS_KEY)["id"]
    h = auth("tok-alex")
    assert client.post(f"/api/v1/recipes/{mine}/send", json={"to": "friend"}, headers=h).status_code == 404
    befriend(client)
    assert client.post(f"/api/v1/recipes/{theirs}/send", json={"to": "friend"}, headers=h).status_code == 404
    assert client.post(f"/api/v1/recipes/{mine}/send", json={"to": "avital"}, headers=h).status_code == 404
    assert client.delete("/api/v1/friends/friend", headers=h).status_code == 204
    assert client.post(f"/api/v1/recipes/{mine}/send", json={"to": "friend"}, headers=h).status_code == 404
    assert client.get("/api/v1/inbox", headers=auth("tok-friend")).json() == []


def test_sending_a_cookbook_and_discarding_it(client, mealie_fake):
    h, fh = auth("tok-alex"), auth("tok-friend")
    cid = new_collection(client, "Winter")
    for name in ["Stew", "Soup"]:
        client.put(f"/api/v1/collections/{cid}/recipes/{own(mealie_fake, name)['id']}", headers=h)
    befriend(client)
    r = client.post(f"/api/v1/collections/{cid}/send", json={"to": "friend"}, headers=h)
    assert r.status_code == 201 and r.json() == {"sent": 2}

    [item] = client.get("/api/v1/inbox", headers=fh).json()
    assert item["title"] == "Winter" and item["count"] == 2 and item["recipeId"] is None
    [book] = client.get("/api/v1/collections", headers=fh).json()
    assert book["id"] == item["collectionId"] and book["count"] == 2
    assert [x["name"] for x in client.get(f"/api/v1/recipes?collection={book['id']}",
                                          headers=fh).json()] == ["Stew", "Soup"]
    # someone else's inbox item is invisible
    assert client.post(f"/api/v1/inbox/{item['id']}/discard", headers=h).status_code == 404

    assert client.post(f"/api/v1/inbox/{item['id']}/discard", headers=fh).status_code == 200
    assert client.get("/api/v1/collections", headers=fh).json() == []
    assert client.get("/api/v1/recipes", headers=fh).json() == []
    assert len(client.get("/api/v1/recipes", headers=h).json()) == 2       # originals untouched
    # an empty cookbook isn't sent
    empty = new_collection(client, "Empty")
    assert client.post(f"/api/v1/collections/{empty}/send", json={"to": "friend"},
                       headers=h).status_code == 422


# ---------- the panel's calendars ----------

def test_calendars_are_managed_by_the_panels_book_only(client, monkeypatch):
    import ambient

    def fake_count(url, days_ahead=30):
        if "broken" in url:
            raise ValueError("not ics")
        return 7
    monkeypatch.setattr(ambient, "count_upcoming", fake_count)
    books.ensure_book(HOME_KEY, "household", "הבית")
    db.set_state("orphan_book", HOME_KEY)
    h = auth("tok-alex")
    assert client.get("/api/v1/me", headers=h).json()["panel"] is True
    assert client.get("/api/v1/panel", headers=h).json()["state"] == "mine"
    assert client.get("/api/v1/me", headers=auth("tok-friend")).json()["panel"] is False

    r = client.post("/api/v1/calendars", json={"url": "webcal://cal.example/secret.ics", "name": " בית "},
                    headers=h)
    assert r.status_code == 201 and r.json() == {"index": 0, "name": "בית", "upcoming": 7}
    for bad in ["ftp://x", "https://cal.example/broken.ics", "https://cal.example/secret.ics"]:
        assert client.post("/api/v1/calendars", json={"url": bad}, headers=h).status_code == 422
    listed = client.get("/api/v1/calendars", headers=h).json()
    assert listed == [{"index": 0, "name": "בית", "shade": listed[0]["shade"], "host": "cal.example",
                       "upcoming": 7, "error": ""}]
    assert "secret" not in str(listed)                   # the private address stays on the server

    # another book can't see or touch them
    fh = auth("tok-friend")
    calls = [client.get("/api/v1/calendars", headers=fh),
             client.post("/api/v1/calendars", json={"url": "https://x.example/a.ics"}, headers=fh),
             client.patch("/api/v1/calendars/0", json={"name": "x"}, headers=fh),
             client.delete("/api/v1/calendars/0", headers=fh)]
    assert [c.status_code for c in calls] == [404] * 4

    assert client.patch("/api/v1/calendars/0", json={"name": "משפחה"}, headers=h).json()["name"] == "משפחה"
    assert client.delete("/api/v1/calendars/5", headers=h).status_code == 404
    assert client.delete("/api/v1/calendars/0", headers=h).status_code == 200
    assert client.get("/api/v1/calendars", headers=h).json() == []


def test_quotes_for_the_rest_screen(client, monkeypatch):
    import app as web
    monkeypatch.setattr(web, "_queue_idle", lambda: db.set_states({"force_idle": "1"}))
    books.ensure_book(HOME_KEY, "household", "הבית")
    db.set_state("orphan_book", HOME_KEY)
    h = auth("tok-alex")
    assert client.get("/api/v1/quotes", headers=h).json() == {"quotes": [], "today": "", "max": 100}
    r = client.post("/api/v1/quotes", json={"text": "  לאט   ובטוח "}, headers=h)
    assert r.status_code == 201 and r.json()["quotes"] == ["לאט ובטוח"] and r.json()["today"] == "לאט ובטוח"
    for bad in ["", "   ", "א" * 101, "לאט ובטוח"]:
        assert client.post("/api/v1/quotes", json={"text": bad}, headers=h).status_code == 422
    client.post("/api/v1/quotes", json={"text": "ב" * 100}, headers=h)
    assert client.get("/api/v1/quotes", headers=h).json()["today"] == "לאט ובטוח"   # holds for the day

    # "another" always moves to a different one, and a rest screen on show is redrawn
    db.set_state("showing", "idle")
    assert client.post("/api/v1/quotes/next", headers=h).json()["today"] == "ב" * 100
    assert db.get_state("force_idle") == "1"
    assert client.post("/api/v1/quotes/next", headers=h).json()["today"] == "לאט ובטוח"

    # a new day picks again; removing today's picks again
    db.set_state("quote_pick", '{"date": "2000-01-01", "text": "לאט ובטוח"}')
    assert client.get("/api/v1/quotes", headers=h).json()["today"] == "ב" * 100
    assert client.patch("/api/v1/quotes/0", json={"text": "ג"}, headers=h).json()["quotes"][0] == "ג"
    left = client.delete("/api/v1/quotes/1", headers=h).json()
    assert left.pop("undo") and left == {"quotes": ["ג"], "today": "ג", "max": 100}
    assert client.delete("/api/v1/quotes/5", headers=h).status_code == 404

    fh = auth("tok-friend")                       # another book: no panel, no quotes
    assert [client.get("/api/v1/quotes", headers=fh).status_code,
            client.post("/api/v1/quotes", json={"text": "x"}, headers=fh).status_code,
            client.post("/api/v1/quotes/next", headers=fh).status_code] == [404] * 3

def test_only_the_panels_book_puts_a_recipe_on_it(client, mealie_fake, monkeypatch):
    import app as web
    shown = []
    monkeypatch.setattr(web, "_select", shown.append)
    r = own(mealie_fake, "Pho")
    db.set_state("orphan_book", HOME_KEY)
    assert client.post(f"/api/v1/recipes/{r['id']}/show", headers=auth("tok-alex")).status_code == 204
    assert shown == [r["slug"]] and db.get_state("recipe_scale") == "1"
    client.post(f"/api/v1/recipes/{r['id']}/show", json={"scale": 2}, headers=auth("tok-alex"))
    assert db.get_state("recipe_scale") == "2"
    client.post(f"/api/v1/recipes/{r['id']}/show", json={"scale": 0.5}, headers=auth("tok-alex"))
    assert db.get_state("recipe_scale") == "0.5" and web._recipe_scale() == 0.5
    shown.clear()

    theirs = own(mealie_fake, "Theirs", key=FRIENDS_KEY)
    res = client.post(f"/api/v1/recipes/{theirs['id']}/show", headers=auth("tok-friend"))
    assert res.status_code == 409 and res.json()["error"] == "no_panel"
    assert client.post(f"/api/v1/recipes/{theirs['id']}/show", headers=auth("tok-alex")).status_code == 404
    assert shown == []


def test_panel_links_to_a_household_with_the_code_it_shows(client, monkeypatch):
    import api
    monkeypatch.setattr(api, "pair_png", lambda: b"PAIR:" + api.pair_code().encode())
    books.ensure_book(HOME_KEY, "household", "הבית")
    db.set_state("orphan_book", HOME_KEY)
    db.set_state("calendars", '[{"name": "פרטי", "url": "https://cal.example/secret.ics"}]')
    h, fh = auth("tok-alex"), auth("tok-friend")
    # linked: the device routes are untouched, and only its book may unlink
    assert client.delete("/api/v1/panel", headers=fh).status_code == 404
    assert client.delete("/api/v1/panel", headers=h).status_code == 204
    assert client.get("/api/v1/panel", headers=fh).json() == {"state": "free"}

    # unlinked: every screen it asks for is the pairing code
    assert client.get("/device/wake").text == "load.png"
    code = client.get("/device/load.png").content.decode().split(":")[1]
    assert client.get("/device/idle.png").content == f"PAIR:{code}".encode()
    proxied = {"X-Forwarded-For": "1.2.3.4"}
    assert client.get("/device/load.png", headers=proxied).status_code == 404

    wrong = "000000" if code != "000000" else "111111"
    assert client.post("/api/v1/panel/link", json={"code": wrong}, headers=fh).status_code == 422
    with db.get_conn() as conn:                  # an expired code is refused
        conn.execute("UPDATE state SET value = '2000-01-01T00:00:00+00:00' WHERE key = 'panel_pair_until'")
    assert client.post("/api/v1/panel/link", json={"code": code}, headers=fh).status_code == 422
    code = client.get("/device/load.png").content.decode().split(":")[1]     # a fresh one
    r = client.post("/api/v1/panel/link", json={"code": f"{code[:3]} {code[3:]}"}, headers=fh)
    assert r.status_code == 200 and r.json() == {"state": "mine"}
    # another household's panel: the old private calendars don't come along
    assert client.get("/api/v1/calendars", headers=fh).json() == []
    # the household without a panel now can pair one of its own; the used code is gone
    assert client.get("/api/v1/panel", headers=h).json() == {"state": "free"}
    assert client.post("/api/v1/panel/link", json={"code": code}, headers=h).status_code == 422
    assert client.get("/api/v1/calendars", headers=h).status_code == 404



def test_panel_controls_battery_style_and_idle(client, monkeypatch):
    import app as web
    styled = []
    monkeypatch.setattr(web, "_apply_style", lambda font, scale, display=None: styled.append((font, scale)))
    monkeypatch.setattr(web, "_idle_png", lambda *a: None)
    db.set_state("orphan_book", HOME_KEY)
    db.set_states({"last_battery_mv": 3950, "last_seen_at": "2026-10-30T08:00:00+00:00"})
    h = auth("tok-alex")
    p = client.get("/api/v1/panel", headers=h).json()
    assert p["battery"]["pct"] == 75 and p["last_seen_at"].startswith("2026-10-30")
    assert p["font"] in [f["key"] for f in p["fonts"]] and p["idle_queued"] is False
    assert client.patch("/api/v1/panel", json={"scale": "115"}, headers=h).status_code == 200
    assert styled == [("", "115")]
    assert client.patch("/api/v1/panel", json={"font": "comic"}, headers=h).status_code == 422
    assert p["display"]["layout"] == "columns" and "never" in p["displayOptions"]["idle_after"]
    for bad in ({"layout": "sideways"}, {"colour": "on"}):
        assert client.patch("/api/v1/panel", json={"display": bad}, headers=h).status_code == 422
    assert client.post("/api/v1/panel/idle", headers=h).status_code == 204
    assert client.get("/api/v1/panel", headers=h).json()["idle_queued"] is True
    # another book sees neither the battery nor the controls
    fh = auth("tok-friend")
    assert client.get("/api/v1/panel", headers=fh).json() == {"state": "free"}
    assert client.patch("/api/v1/panel", json={"scale": "90"}, headers=fh).status_code == 404
    assert client.post("/api/v1/panel/idle", headers=fh).status_code == 404


def test_a_long_press_puts_the_panel_in_pairing_mode_until_linked(client, monkeypatch):
    import api
    monkeypatch.setattr(api, "pair_png", lambda: b"PAIR:" + api.pair_code().encode())
    books.ensure_book(HOME_KEY, "household", "הבית")
    db.set_state("orphan_book", HOME_KEY)
    h = auth("tok-alex")
    assert client.get("/api/v1/panel", headers=h).json()["state"] == "mine"
    assert client.get("/device/wake?v=2&cause=pair").text == "load.png"
    assert client.get("/api/v1/panel", headers=h).json() == {"state": "free"}
    code = client.get("/device/load.png").content.decode().split(":")[1]
    # every key and the timer keep it on the code; a timer wake redraws only a stale one
    assert client.get("/device/wake?cause=next").text == "load.png"
    assert client.get("/device/next.png").content == f"PAIR:{code}".encode()
    assert client.get("/device/wake?cause=timer").text == "none"
    with db.get_conn() as conn:
        conn.execute("UPDATE state SET value = '2000-01-01T00:00:00+00:00' WHERE key = 'panel_pair_until'")
    assert client.get("/device/wake?cause=timer").text == "load.png"
    code = client.get("/device/load.png").content.decode().split(":")[1]
    # the same household links it back, and keeps its calendars
    assert client.post("/api/v1/panel/link", json={"code": code}, headers=h).json() == {"state": "mine"}
    assert client.get("/api/v1/calendars", headers=h).status_code == 200


def test_each_household_has_its_own_panel_on_one_server(client, mealie_fake, monkeypatch):
    import api
    import app as web
    monkeypatch.setattr(api, "pair_png", lambda: b"PAIR:" + api.pair_code().encode())
    monkeypatch.setattr(web, "_select", lambda slug: db.set_state("selected_slug", slug))
    import ambient
    monkeypatch.setattr(ambient, "count_upcoming", lambda url, days_ahead=30: 1)
    books.ensure_book(HOME_KEY, "household", "הבית")
    db.set_state("orphan_book", HOME_KEY)
    h, fh = auth("tok-alex"), auth("tok-friend")
    # the first panel (no ?panel=) stays the home book's, as before
    db.set_states({"last_battery_mv": 3950, "calendars": '[{"name": "בית", "url": "https://x/a.ics"}]'})
    assert client.get("/api/v1/panel", headers=h).json()["battery"]["pct"] == 75

    # a second panel calls in: it waits for a code; the first is untouched
    assert client.get("/device/wake?panel=friend&cause=timer&battery_mv=3700").text == "load.png"
    code = client.get("/device/load.png?panel=friend").content.decode().split(":")[1]
    assert client.get("/api/v1/panel", headers=fh).json() == {"state": "free"}
    assert client.post("/api/v1/panel/link", json={"code": code}, headers=fh).json() == {"state": "mine"}

    # each book now sees and drives only its own panel
    mine, theirs = (client.get("/api/v1/panel", headers=x).json() for x in (h, fh))
    assert mine["state"] == theirs["state"] == "mine"
    client.get("/device/wake?panel=friend&cause=timer&battery_mv=3700")
    assert client.get("/api/v1/panel", headers=fh).json()["battery"]["pct"] == 25
    assert client.get("/api/v1/panel", headers=h).json()["battery"]["pct"] == 75
    assert client.get("/api/v1/calendars", headers=fh).json() == []
    assert [c["name"] for c in client.get("/api/v1/calendars", headers=h).json()] == ["בית"]
    r = own(mealie_fake, "Theirs", key=FRIENDS_KEY)
    assert client.post(f"/api/v1/recipes/{r['id']}/show", headers=fh).status_code == 204
    with db.on_panel("friend"):
        assert db.get_state("selected_slug") == r["slug"]
    assert db.get_state("selected_slug") != r["slug"]

    # a household pairing another panel lets go of the one it had
    client.get("/device/wake?panel=kitchen-2&cause=load")
    code2 = client.get("/device/load.png?panel=kitchen-2").content.decode().split(":")[1]
    assert client.post("/api/v1/panel/link", json={"code": code2}, headers=fh).status_code == 200
    with db.on_panel("friend"):
        assert api.panel_owner() == ""
    assert client.get("/device/wake?panel=friend&cause=load").text == "load.png"
    assert client.get("/device/load.png?panel=friend").content.startswith(b"PAIR:")
    # a made-up panel name is refused
    assert client.get("/device/wake?panel=../x").status_code == 404


def test_the_pairing_screen_carries_a_qr_to_the_app(monkeypatch):
    import api
    import app as web
    seen = {}
    monkeypatch.setattr(web.render, "render_error_png", lambda *a, **kw: seen.update(kw) or b"png")
    api._pair_png_cache.clear()
    assert api.pair_png() == b"png"
    assert seen["qr"].startswith("<svg") and len(api.pair_code()) == 6


# ---------- comments and the conversation with a friend ----------

def test_comments_are_the_books_and_a_sent_copy_is_a_conversation(client, mealie_fake):
    src = own(mealie_fake, "Soup")["id"]
    h, ah, fh = auth("tok-alex"), auth("tok-avital"), auth("tok-friend")
    # the household shares a recipe's comments; nobody else sees them
    r = client.post(f"/api/v1/recipes/{src}/comments", json={"body": " פחות מלח "}, headers=ah)
    assert r.status_code == 201 and r.json()["body"] == "פחות מלח" and r.json()["mine"] is True
    mine = client.get(f"/api/v1/recipes/{src}/comments", headers=h).json()
    assert [(c["author"], c["mine"]) for c in mine["comments"]] == [("Avital", False)]
    assert mine["threads"] == [] and mine["sentBy"] is None
    assert client.get(f"/api/v1/recipes/{src}/comments", headers=fh).status_code == 404
    assert client.post(f"/api/v1/recipes/{src}/comments", json={"body": "x"}, headers=fh).status_code == 404
    for bad in ["", "   ", "x" * 1001]:
        assert client.post(f"/api/v1/recipes/{src}/comments", json={"body": bad}, headers=h).status_code == 422

    # sending with a note starts the conversation on the friend's copy
    befriend(client)
    assert client.post(f"/api/v1/recipes/{src}/send", json={"to": "friend", "note": "נסו עם כבש"},
                       headers=h).status_code == 201
    [item] = client.get("/api/v1/inbox", headers=fh).json()
    assert item["note"] == "נסו עם כבש"
    copy = item["recipeId"]
    theirs = client.get(f"/api/v1/recipes/{copy}/comments", headers=fh).json()
    assert theirs["sentBy"] == "Alex" and [c["body"] for c in theirs["comments"]] == ["נסו עם כבש"]
    assert "פחות מלח" not in str(theirs)                 # the household's own comments stay home
    client.post(f"/api/v1/recipes/{copy}/comments", json={"body": "יצא מעולה"}, headers=fh)

    # the sender's household sees the conversation on the original and answers there
    mine = client.get(f"/api/v1/recipes/{src}/comments", headers=ah).json()
    [thread] = mine["threads"]
    assert thread["copyId"] == copy and thread["friend"] == "Friend"
    assert [c["body"] for c in thread["comments"]] == ["נסו עם כבש", "יצא מעולה"]
    r = client.post(f"/api/v1/recipes/{src}/comments", json={"body": "שמח לשמוע", "thread": copy}, headers=h)
    assert r.status_code == 201
    assert [c["body"] for c in client.get(f"/api/v1/recipes/{copy}/comments", headers=fh).json()["comments"]] \
        == ["נסו עם כבש", "יצא מעולה", "שמח לשמוע"]
    # a thread must be a copy of this recipe
    other = own(mealie_fake, "Other")["id"]
    assert client.post(f"/api/v1/recipes/{other}/comments", json={"body": "x", "thread": copy},
                       headers=h).status_code == 404

    # only the author deletes a comment
    cid = r.json()["id"]
    assert client.delete(f"/api/v1/comments/{cid}", headers=fh).status_code == 404
    assert client.delete(f"/api/v1/comments/{cid}", headers=h).status_code == 200
    # discarding the copy ends the conversation
    client.post(f"/api/v1/inbox/{item['id']}/discard", headers=fh)
    assert client.get(f"/api/v1/recipes/{src}/comments", headers=h).json()["threads"] == []


def test_a_suggestion_is_a_comment_with_a_kind(client, mealie_fake):
    src = own(mealie_fake, "Soup")["id"]
    h, url = auth("tok-alex"), f"/api/v1/recipes/{src}/comments"
    assert client.post(url, json={"body": "ישן"}, headers=h).json()["kind"] == "comment"  # older apps send none
    r = client.post(url, json={"body": "עם אטריות זכוכית", "kind": "suggestion"}, headers=h)
    assert r.status_code == 201 and r.json()["kind"] == "suggestion"
    assert [c["kind"] for c in client.get(url, headers=h).json()["comments"]] == ["comment", "suggestion"]
    assert client.post(url, json={"body": "x", "kind": "vote"}, headers=h).status_code == 422


def test_a_firestore_outage_falls_back_to_the_last_households_seen(client, monkeypatch):
    import accounts
    h = auth("tok-alex")
    assert client.get("/api/v1/me", headers=h).json()["book"] == HOME_KEY     # seen once, remembered
    accounts.forget()

    def quota(uid):
        raise RuntimeError("429 Quota exceeded")
    monkeypatch.setattr(accounts, "households_for", quota)
    r = client.get("/api/v1/me", headers=h)
    assert r.status_code == 200 and r.json()["book"] == HOME_KEY
    # never seen before: a clear 503, not a crash (which the app shows as "no connection")
    r = client.get("/api/v1/me", headers=auth("tok-avital"))
    assert r.status_code == 503 and r.json()["error"] == "accounts_unavailable"


def test_household_members_are_never_friends(client):
    client.get("/api/v1/me", headers=auth("tok-avital"))
    r = client.post(f"/api/v1/friends/invites/{invite(client)}/accept", headers=auth("tok-avital"))
    assert r.status_code == 422 and r.json()["error"] == "same_household"
    # a friendship from before the rule is hidden, and nothing can be sent through it
    with db.get_conn() as conn:
        conn.execute("INSERT INTO friendships (uid_a, uid_b) VALUES ('alex', 'avital')")
    assert client.get("/api/v1/friends", headers=auth("tok-alex")).json() == []


# ---------- the Flutter app's core: min version, early users, reports, CORS ----------

def test_app_config_is_public_and_from_env(client, monkeypatch):
    assert client.get("/api/v1/app-config").json() == {"minVersion": "0.0.0", "message": ""}
    monkeypatch.setenv("APP_MIN_VERSION", "5.0.1")
    assert client.get("/api/v1/app-config").json()["minVersion"] == "5.0.1"


def test_early_users_from_env(client, monkeypatch):
    assert client.get("/api/v1/me", headers=auth("tok-alex")).json()["early"] is False
    monkeypatch.setenv("APP_EARLY_USERS", "someone@x.com, ALEX@example.com")
    assert client.get("/api/v1/me", headers=auth("tok-alex")).json()["early"] is True
    assert client.get("/api/v1/me", headers=auth("tok-avital")).json()["early"] is False


def test_report_goes_to_telegram(client, monkeypatch):
    import api
    body = {"text": "it broke", "version": "5.0.0", "platform": "android",
            "errors": ["X1 boom"], "diagnostics": ["גרסה: 5.0.0"]}
    assert client.post("/api/v1/report", json=body).status_code == 401
    # Not configured: says so instead of pretending.
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    r = client.post("/api/v1/report", json=body, headers=auth("tok-stranger"))
    assert r.status_code == 503 and r.json()["error"] == "report_unavailable"

    sent = []

    class Ok:
        def raise_for_status(self):
            pass

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")
    monkeypatch.setattr(api.requests, "post", lambda url, json, timeout: sent.append(json) or Ok())
    # Someone with no book yet can report too.
    assert client.post("/api/v1/report", json=body, headers=auth("tok-stranger")).status_code == 204
    assert "it broke" in sent[0]["text"] and "s@example.com" in sent[0]["text"]
    assert "X1 boom" in sent[0]["text"]


def test_report_with_a_screenshot(client, monkeypatch):
    import api
    import base64
    calls = []

    class Ok:
        def raise_for_status(self):
            pass

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")
    monkeypatch.setattr(api.requests, "post", lambda url, **kw: calls.append((url, kw)) or Ok())
    body = {"text": "look", "screenshot": base64.b64encode(b"\xff\xd8jpeg").decode()}
    assert client.post("/api/v1/report", json=body, headers=auth("tok-stranger")).status_code == 204
    assert calls[0][0].endswith("/sendMessage") and calls[1][0].endswith("/sendPhoto")
    assert calls[1][1]["files"]["photo"][1] == b"\xff\xd8jpeg"
    bad = client.post("/api/v1/report", json={"text": "x", "screenshot": "not base64!"},
                      headers=auth("tok-stranger"))
    assert bad.status_code == 422 and bad.json()["error"] == "bad_screenshot"


def test_health_reports_the_last_backup(client, monkeypatch):
    import api
    monkeypatch.setattr(api.db, "get_state", lambda key, default=None: "2026-10-16T03:30")
    assert client.get("/api/v1/health").json() == {"ok": True, "last_backup": "2026-10-16T03:30"}

    def down(*a, **k):
        raise RuntimeError("db down")
    monkeypatch.setattr(api.db, "get_state", down)
    assert client.get("/api/v1/health").json() == {"ok": True, "last_backup": None}


def test_cors_allows_hosting_preview_channels_only(client):
    def allowed(origin):
        r = client.options("/api/v1/me", headers={
            "Origin": origin, "Access-Control-Request-Method": "GET"})
        return r.headers.get("access-control-allow-origin") == origin
    assert allowed("https://alex-recipe-book.web.app")
    assert allowed("https://alex-recipe-book--next-a1b2c3d4.web.app")
    assert not allowed("https://evil.web.app")
    assert not allowed("https://alex-recipe-book--next.web.app.evil.com")


# ---------- shared books ----------

def _shared(client, title="Family"):
    r = client.post("/api/v1/books", json={"title": title}, headers=auth("tok-alex"))
    assert r.status_code == 201
    return r.json()["key"]


def test_shared_book_members_add_people_they_know(client, mealie_fake):
    key = _shared(client)
    me = client.get("/api/v1/me", headers=auth("tok-alex")).json()
    assert me["book"] == HOME_KEY                                 # still opens on the household
    b = next(b for b in me["books"] if b["key"] == key)
    assert b["kind"] == "shared" and [m["uid"] for m in b["members"]] == ["alex"]
    # strangers can't be added, nor can a non-member open or add to it
    client.get("/api/v1/me", headers=auth("tok-stranger"))
    assert client.post(f"/api/v1/books/{key}/members", json={"uid": "stranger"},
                       headers=auth("tok-alex")).status_code == 404
    assert client.post(f"/api/v1/books/{key}/members", json={"uid": "alex"},
                       headers=auth("tok-friend")).status_code == 404
    assert client.get("/api/v1/me", headers=auth("tok-friend", key)).json()["book"] == FRIENDS_KEY
    befriend(client)
    assert client.post(f"/api/v1/books/{key}/members", json={"uid": "friend"},
                       headers=auth("tok-alex")).status_code == 204
    client.get("/api/v1/me", headers=auth("tok-avital"))
    # the new member invites someone from their own side: the household mate is not theirs
    assert client.post(f"/api/v1/books/{key}/members", json={"uid": "avital"},
                       headers=auth("tok-friend")).status_code == 404
    assert client.post(f"/api/v1/books/{key}/members", json={"uid": "avital"},
                       headers=auth("tok-alex")).status_code == 204
    fme = client.get("/api/v1/me", headers=auth("tok-friend", key)).json()
    assert fme["book"] == key
    assert {m["uid"] for m in fme["books"][-1]["members"]} == {"alex", "friend", "avital"}


def test_shared_book_recipes_say_who_added_them(client, mealie_fake):
    key = _shared(client)
    befriend(client)
    client.post(f"/api/v1/books/{key}/members", json={"uid": "friend"}, headers=auth("tok-alex"))
    mine = own(mealie_fake, "Soup")["id"]
    r = client.post(f"/api/v1/recipes/{mine}/copy", json={"book": key}, headers=auth("tok-alex"))
    assert r.status_code == 201
    copy = r.json()["id"]
    listed = client.get("/api/v1/recipes", headers=auth("tok-friend", key)).json()
    assert [(x["id"], x["addedBy"]) for x in listed] == [(copy, "alex")]
    # a plain recipe, not a conversation with whoever copied it
    assert client.get(f"/api/v1/recipes/{copy}/comments", headers=auth("tok-friend", key)).json()["sentBy"] is None
    # every member edits; the original stays in the household
    assert client.patch(f"/api/v1/recipes/{copy}", json={"name": "Soup 2"},
                        headers=auth("tok-friend", key)).status_code == 200
    assert client.get(f"/api/v1/recipes/{mine}", headers=auth("tok-friend")).status_code == 404
    # a book the caller isn't in, or the one it's already in, is refused
    assert client.post(f"/api/v1/recipes/{mine}/copy", json={"book": FRIENDS_KEY},
                       headers=auth("tok-alex")).status_code == 404
    assert client.post(f"/api/v1/recipes/{copy}/copy", json={"book": key},
                       headers=auth("tok-alex")).status_code == 404
    import push
    assert push.readers(key) == {"alex", "friend"}


def test_leaving_a_shared_book(client):
    key = _shared(client)
    assert client.delete(f"/api/v1/books/{key}/members/me", headers=auth("tok-alex")).status_code == 204
    assert all(b["key"] != key for b in client.get("/api/v1/me", headers=auth("tok-alex")).json()["books"])
    assert client.delete(f"/api/v1/books/{key}/members/me", headers=auth("tok-alex")).status_code == 404


def test_creates_in_a_shared_book_count_against_your_own(client):
    key = _shared(client)
    books.count_create(HOME_KEY)
    assert client.get("/api/v1/me", headers=auth("tok-alex", key)).json()["createsThisMonth"] == 1


def test_avatar_is_picked_and_shown_to_friends(client):
    h = auth("tok-alex")
    assert client.get("/api/v1/me", headers=h).json()["avatar"] is None
    assert client.patch("/api/v1/me", json={"avatar": 19}, headers=h).status_code == 422
    assert client.patch("/api/v1/me", json={"avatar": 5}, headers=h).json()["avatar"] == 5
    befriend(client)
    assert client.get("/api/v1/friends", headers=auth("tok-friend")).json()[0]["avatar"] == 5
    assert client.patch("/api/v1/me", json={"avatar": -1}, headers=h).json()["avatar"] is None


def test_screen_settings_are_kept_and_shape_the_panel(client):
    import app as web
    import render
    db.set_state("orphan_book", HOME_KEY)
    h = auth("tok-alex")
    r = client.patch("/api/v1/panel", json={"display": {"layout": "stacked", "idle_after": "never",
                                                         "days": "3", "meta": "off"}}, headers=h)
    assert r.status_code == 200
    d = r.json()["display"]
    assert (d["layout"], d["idle_after"], d["days"], d["spacing"]) == ("stacked", "never", "3", "normal")
    # one change keeps the others
    d = client.patch("/api/v1/panel", json={"display": {"spacing": "airy"}}, headers=h).json()["display"]
    assert d["layout"] == "stacked" and d["spacing"] == "airy"
    st = render._style(web._style())
    assert st["line_height"] == 1.75
    assert render._meta_line({"servings": "4", "time_minutes": "30"}, 1, web._style()) == ""
    # never: a panel on a recipe stays on it
    db.set_states({"showing": "recipe", "last_press_at": "2020-01-01T00:00:00+00:00"})
    assert web._idle_due() is False


def test_previous_stops_at_page_one_and_next_wraps(client, monkeypatch):
    import app as web
    monkeypatch.setattr(web, "_cached", lambda *a: True)
    monkeypatch.setattr(web, "_get_device_pages", lambda *a: [b"p1", b"p2", b"p3", b"p4"])
    books.ensure_book(HOME_KEY, "household", "הבית")
    db.set_state("orphan_book", HOME_KEY)
    db.set_states({"selected_slug": "soup", "page_slug": "", "page_index": 0})
    seen = [client.get(f"/device/{k}.png").content for k in ("prev", "prev", "next", "prev", "prev")]
    assert seen == [b"p1", b"p1", b"p2", b"p1", b"p1"]
    for _ in range(3):
        client.get("/device/next.png")
    assert client.get("/device/next.png").content == b"p1"
