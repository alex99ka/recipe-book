"""The app in Russian and English: each recipe translated once from its
Hebrew, kept until the Hebrew changes, prices still keyed to the Hebrew."""
import api
import db
from conftest import LANG_CALLS, auth, wait_for
from test_api import own


def ru(token="tok-alex"):
    return {**auth(token), "X-Lang": "ru"}


def test_hebrew_stays_the_default_and_unknown_languages_fall_back(client, mealie_fake):
    r = own(mealie_fake, "Soup")
    db.upsert_translation("soup", "מרק", "בצל", "לבשל.", "2", "10 דקות", r["updatedAt"])
    for h in (auth("tok-alex"), {**auth("tok-alex"), "X-Lang": "fr"}):
        assert client.get(f"/api/v1/recipes/{r['id']}", headers=h).json()["title"] == "מרק"
    assert LANG_CALLS == []


def test_list_titles_translated_once_in_one_call(client, mealie_fake):
    for name in ("Soup", "Cake"):
        r = own(mealie_fake, name)
        db.upsert_translation(name.lower(), f"he-{name}", "x", "y", "", "", r["updatedAt"])
    first = client.get("/api/v1/recipes", headers=ru()).json()
    assert {x["title"] for x in first} == {"he-Soup", "he-Cake"}      # meanwhile: the Hebrew
    assert wait_for(lambda: len(db.list_lang("ru")) == 2)
    second = client.get("/api/v1/recipes", headers=ru()).json()
    assert {x["title"] for x in second} == {"ru:he-Soup", "ru:he-Cake"}
    assert all(x["translated"] for x in second)
    assert LANG_CALLS == [("titles", "ru", 2)]
    # Searching finds it by the translated name too.
    found = client.get("/api/v1/recipes?q=ru:he-cake", headers=ru()).json()
    assert [x["title"] for x in found] == ["ru:he-Cake"]


def test_detail_translated_once_then_kept(client, mealie_fake):
    r = own(mealie_fake, "Soup")
    db.upsert_translation("soup", "מרק", "בצל\nמלח", "לחתוך.\nלבשל.", "2", "10 דקות", r["updatedAt"])
    first = client.get(f"/api/v1/recipes/{r['id']}", headers=ru()).json()
    assert first["translating"] is True and first["translated"] is False
    assert first["ingredients"] == ["בצל", "מלח"]                    # the Hebrew meanwhile
    assert wait_for(lambda: (db.get_lang("soup", "ru") or {}).get("ingredients"))
    d = client.get(f"/api/v1/recipes/{r['id']}", headers=ru()).json()
    assert d["translated"] is True and not d["translating"]
    assert d["title"] == "ru:מרק"
    assert d["ingredients"] == ["ru:בצל", "ru:מלח"] and d["steps"] == ["ru:לחתוך.", "ru:לבשל."]
    assert [p["line"] for p in d["prices"]] == ["ru:בצל", "ru:מלח"]
    client.get(f"/api/v1/recipes/{r['id']}", headers=ru())
    assert LANG_CALLS == [("recipe", "ru", "מרק")]                   # once, not per open
    # English is its own translation; Hebrew readers never see either.
    assert client.get(f"/api/v1/recipes/{r['id']}", headers=auth("tok-alex")).json()["title"] == "מרק"


def test_new_hebrew_means_a_new_translation(client, mealie_fake):
    r = own(mealie_fake, "Soup")
    db.upsert_translation("soup", "מרק", "בצל", "לבשל.", "2", "", r["updatedAt"])
    client.get(f"/api/v1/recipes/{r['id']}", headers=ru())
    assert wait_for(lambda: (db.get_lang("soup", "ru") or {}).get("ingredients"))
    db.upsert_translation("soup", "מרק עגבניות", "בצל", "לבשל.", "2", "", r["updatedAt"])
    stale = client.get(f"/api/v1/recipes/{r['id']}", headers=ru()).json()
    assert stale["title"] == "מרק עגבניות" and stale["translating"]   # never the old words
    assert wait_for(lambda: db.get_lang("soup", "ru")["title"] == "ru:מרק עגבניות")


def test_untranslated_recipe_gets_hebrew_then_russian(client, mealie_fake):
    r = own(mealie_fake, "Stew", ingredients=["1 onion"], steps=["Cook."])
    client.get(f"/api/v1/recipes/{r['id']}", headers=ru())
    assert wait_for(lambda: (db.get_lang("stew", "ru") or {}).get("ingredients"))
    d = client.get(f"/api/v1/recipes/{r['id']}", headers=ru()).json()
    assert d["ingredients"] == ["ru:עב:1 onion"]


def test_prices_saved_from_russian_land_on_the_hebrew_lines(client, mealie_fake):
    r = own(mealie_fake, "Rice")
    db.upsert_translation("rice", "אורז", "כוס אורז\nמלח", "לבשל.", "2", "", r["updatedAt"])
    client.get(f"/api/v1/recipes/{r['id']}", headers=ru())
    assert wait_for(lambda: (db.get_lang("rice", "ru") or {}).get("ingredients"))
    out = client.put(f"/api/v1/recipes/{r['id']}/prices", headers=ru(),
                     json=[{"line": "ru:כוס אורז", "price": "4.5"}, {"line": "ru:מלח", "price": ""}]
                     ).json()
    assert [(p["line"], p["price"]) for p in out["prices"]] == [("ru:כוס אורז", 4.5), ("ru:מלח", None)]
    assert [p["line"] for p in db.get_prices(r["id"])] == ["כוס אורז", "מלח"]
    he = client.get(f"/api/v1/recipes/{r['id']}/prices", headers=auth("tok-alex")).json()
    assert [p["price"] for p in he["prices"]] == [4.5, None]


def test_a_list_does_not_ask_twice_while_titles_are_on_the_way(client, mealie_fake, monkeypatch):
    import threading

    import ai
    gate = threading.Event()
    calls = []

    def slow(lang, titles):
        calls.append(len(titles))
        gate.wait(5)
        return [f"{lang}:{t}" for t in titles]

    monkeypatch.setattr(ai, "translate_titles", slow)
    r = own(mealie_fake, "Soup")
    db.upsert_translation("soup", "מרק", "x", "y", "", "", r["updatedAt"])
    client.get("/api/v1/recipes", headers=ru())
    client.get("/api/v1/recipes", headers=ru())
    gate.set()
    assert wait_for(lambda: db.get_lang("soup", "ru") is not None)
    assert calls == [1]
    assert not api._titling


def test_the_web_app_may_send_its_language(client):
    """The site's browser asks first; without X-Lang allowed every call fails as offline."""
    r = client.options("/api/v1/recipes", headers={
        "Origin": "https://alex-recipe-book.web.app", "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "authorization,x-book,x-lang"})
    assert r.status_code == 200
    assert "x-lang" in r.headers["access-control-allow-headers"].lower()
