"""POST /undo/{id}: what a delete or a replacement took away comes back as it was."""
import api
import books
import db
from conftest import FRIENDS_KEY, HOME_KEY, auth
from test_api import befriend, new_collection, own

H = auth("tok-alex")


def undo(client, r, h=H):
    assert r.status_code == 200, r.text
    return client.post(f"/api/v1/undo/{r.json()['undo']}", headers=h)


def table(name, order):
    with db.get_conn() as conn:
        return conn.execute(f"SELECT * FROM {name} ORDER BY {order}").fetchall()


def test_a_deleted_recipe_is_hidden_and_comes_back_whole(client, mealie_fake):
    db.set_state("orphan_book", HOME_KEY)            # an unowned Mealie recipe would be adopted
    rid = own(mealie_fake, "Soup")["id"]
    winter = new_collection(client, "Winter")
    client.put(f"/api/v1/collections/{winter}/recipes/{rid}", headers=H)
    client.post(f"/api/v1/recipes/{rid}/comments", json={"body": "a", "kind": "suggestion"}, headers=H)
    client.post(f"/api/v1/recipes/{rid}/comments", json={"body": "b"}, headers=auth("tok-avital"))
    client.put(f"/api/v1/recipes/{rid}/rating", json={"stars": 4}, headers=H)
    names = {"book_recipes": "recipe_id", "collection_recipes": "recipe_id", "recipe_comments": "id",
             "ratings": "recipe_id"}
    before = {n: table(n, o) for n, o in names.items()}
    gone = client.delete(f"/api/v1/recipes/{rid}", headers=H)
    assert client.get("/api/v1/recipes", headers=H).json() == []
    assert client.get(f"/api/v1/recipes/{rid}", headers=H).status_code == 404
    assert "Soup" not in client.get("/").text        # the pages on the home network too
    assert "soup" in mealie_fake.recipes
    api.purge_trash()                                # too early: nothing goes
    assert undo(client, gone).status_code == 204
    assert {n: table(n, o) for n, o in names.items()} == before
    assert client.get(f"/api/v1/recipes/{rid}", headers=H).json()["collections"] == [winter]
    assert undo(client, gone).status_code == 404     # once


def test_only_whoever_did_it_while_in_the_book(client, mealie_fake):
    rid = own(mealie_fake, "Soup")["id"]
    gone = client.delete(f"/api/v1/recipes/{rid}", headers=H)
    assert undo(client, gone, auth("tok-friend")).status_code == 404
    assert undo(client, gone, auth("tok-avital")).status_code == 404
    with db.get_conn() as conn:
        conn.execute("UPDATE trash SET book_key = %s", (FRIENDS_KEY,))
    assert undo(client, gone).status_code == 404


def test_purge_keeps_the_row_when_mealie_fails(client, mealie_fake, monkeypatch):
    import mealie_client
    import pytest
    rid = own(mealie_fake, "Soup")["id"]
    client.delete(f"/api/v1/recipes/{rid}", headers=H)
    with db.get_conn() as conn:
        conn.execute("UPDATE trash SET deleted_at = now() - interval '8 days'")
    with monkeypatch.context() as m:
        m.setattr(mealie_client, "delete_recipe", lambda slug: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            api.purge_trash()
    assert books.trashed_recipe_ids() == {rid}
    api.purge_trash()
    assert books.trashed_recipe_ids() == set() and mealie_fake.recipes == {}


def test_cookbook_with_its_cover_and_order(client, mealie_fake):
    a, b = own(mealie_fake, "A")["id"], own(mealie_fake, "B")["id"]
    c = new_collection(client, "Winter")
    for rid in (b, a):
        client.put(f"/api/v1/collections/{c}/recipes/{rid}", headers=H)
    with db.get_conn() as conn:
        conn.execute("UPDATE collections SET cover = %s, cover_v = 'v1'", (b"\x00\xffwebp",))
    before = table("collections", "id"), table("collection_recipes", "added_at")
    out = client.delete(f"/api/v1/collections/{c}/recipes/{b}", headers=H)
    assert books.collection_recipe_ids(c) == [a]
    assert undo(client, out).status_code == 204 and books.collection_recipe_ids(c) == [b, a]
    gone = client.delete(f"/api/v1/collections/{c}", headers=H)
    assert table("collections", "id") == []
    assert undo(client, gone).status_code == 204
    assert (table("collections", "id"), table("collection_recipes", "added_at")) == before
    reset = client.delete(f"/api/v1/collections/{c}/cover", headers=H)
    assert books.cover(c)["cover"] is None
    assert undo(client, reset).status_code == 204
    assert table("collections", "id") == before[0]
    # a recipe deleted for good since: the cookbook comes back without it
    gone = client.delete(f"/api/v1/collections/{c}", headers=H)
    books.remove_recipe(a)
    assert undo(client, gone).status_code == 204 and books.collection_recipe_ids(c) == [b]


def test_comment_and_its_recipe_gone_since(client, mealie_fake):
    rid = own(mealie_fake, "Soup")["id"]
    add = lambda: client.post(f"/api/v1/recipes/{rid}/comments", json={"body": "a"}, headers=H).json()["id"]
    cid = add()
    before = table("recipe_comments", "id")
    assert undo(client, client.delete(f"/api/v1/comments/{cid}", headers=H)).status_code == 204
    assert table("recipe_comments", "id") == before
    gone = client.delete(f"/api/v1/comments/{cid}", headers=H)
    books.remove_recipe(rid)
    assert undo(client, gone).status_code == 409


def test_photo_prices_and_plan(client, mealie_fake):
    rid = own(mealie_fake, "Rice", ingredients=["rice", "salt"])["id"]
    put = lambda data: client.put(f"/api/v1/recipes/{rid}/photo", headers=H,
                                  files={"photo": ("p.jpg", data, "image/jpeg")})
    first = put(b"ONE")
    second = put(b"TWO")
    assert undo(client, second).status_code == 204 and mealie_fake.images[rid] == b"ONE"
    assert undo(client, first).status_code == 204 and mealie_fake.recipes["rice"]["image"] is None
    price = lambda p: client.put(f"/api/v1/recipes/{rid}/prices", headers=H,
                                 json=[{"line": "rice", "price": p}, {"line": "salt", "price": ""}])
    price("4.5")
    before = db.get_prices(rid)
    assert undo(client, price("9")).status_code == 204 and db.get_prices(rid) == before
    client.put(f"/api/v1/recipes/{rid}/plan", headers=H)
    since = client.get(f"/api/v1/recipes/{rid}", headers=H).json()["plannedAt"]
    client.delete(f"/api/v1/recipes/{rid}/plan", headers=H)
    client.put(f"/api/v1/recipes/{rid}/plan", params={"at": since}, headers=H)
    assert client.get(f"/api/v1/recipes/{rid}", headers=H).json()["plannedAt"] == since
    client.put(f"/api/v1/recipes/{rid}/plan", params={"at": "2999-01-01T00:00:00Z"}, headers=H)
    assert client.get(f"/api/v1/recipes/{rid}", headers=H).json()["plannedAt"] < "2999"


def test_inbox_keep_and_discard(client, mealie_fake):
    befriend(client)
    fh = auth("tok-friend")
    rid = own(mealie_fake, "Soup")["id"]
    c = new_collection(client, "Winter")
    client.put(f"/api/v1/collections/{c}/recipes/{rid}", headers=H)
    client.post(f"/api/v1/collections/{c}/send", json={"to": "friend", "note": "hi"}, headers=H)
    before = {n: table(n, o) for n, o in
              {"inbox": "id", "collections": "id", "book_recipes": "recipe_id", "collection_recipes": "recipe_id"}.items()}
    item = client.get("/api/v1/inbox", headers=fh).json()[0]["id"]
    for what in ("keep", "discard"):
        done = client.post(f"/api/v1/inbox/{item}/{what}", headers=fh)
        assert client.get("/api/v1/inbox", headers=fh).json() == []
        assert len(client.get("/api/v1/recipes", headers=fh).json()) == (1 if what == "keep" else 0)
        assert undo(client, done, fh).status_code == 204
        assert {n: table(n, "recipe_id" if "recipes" in n else "id") for n in before} == before


def test_popup_with_its_picture(client):
    a = auth("tok-admin")
    p = client.post("/api/v1/popups", headers=a, json={
        "body": "x", "apps": ["recipe"], "start": "2000-01-01", "end": "2999-01-01"}).json()
    assert p["image"] is None and client.get(f"/api/v1/popups/{p['id']}/image").status_code == 404
    with db.get_conn() as conn:
        conn.execute("UPDATE popups SET image = %s", (b"RIFF\x00\xff",))
    shown = client.get("/api/v1/popups?app=recipe").json()
    pic = client.get(shown[0]["image"])               # public
    assert pic.content == b"RIFF\x00\xff" and pic.headers["content-type"] == "image/webp"
    gone = client.delete(f"/api/v1/popups/{p['id']}", headers=a)
    assert client.get("/api/v1/popups?app=recipe").json() == []
    assert undo(client, gone).status_code == 404 and undo(client, gone, a).status_code == 204
    assert client.get("/api/v1/popups?app=recipe").json() == shown


def test_calendar_and_quote_go_back_to_their_place(client, monkeypatch):
    import ambient
    monkeypatch.setattr(ambient, "count_upcoming", lambda url, days_ahead=30: 3)
    books.ensure_book(HOME_KEY, "household", "x")
    db.set_state("orphan_book", HOME_KEY)
    for n in ("a", "b", "c"):
        client.post("/api/v1/calendars", json={"url": f"https://cal.example/{n}.ics", "name": n}, headers=H)
        client.post("/api/v1/quotes", json={"text": n}, headers=H)
    names = lambda: [c["name"] for c in client.get("/api/v1/calendars", headers=H).json()]
    quotes = lambda: client.get("/api/v1/quotes", headers=H).json()["quotes"]
    for path, get in (("calendars", names), ("quotes", quotes)):
        gone = client.delete(f"/api/v1/{path}/1", headers=H)
        assert get() == ["a", "c"]
        assert undo(client, gone).status_code == 204 and get() == ["a", "b", "c"]
