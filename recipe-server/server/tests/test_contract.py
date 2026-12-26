"""Contract samples: what the recipe book app (and the to-do app's /import#)
read from this server, saved as JSON in tests/contract/ from the real routes.

The app's test (recipe-book test/contract_test.dart) checks every field its
models read is in these samples; the to-do app does the same for import.json and popups.json.
This test fails when an answer's shape (keys and value types) moves away from
the saved sample. After a deliberate change, rerun it with UPDATE_CONTRACT=1
and commit the new samples (tell the to-do app in OPERATION.md if import.json or popups.json
changed).
"""
import json
import os
from pathlib import Path
from urllib.parse import unquote

import ai
import books
import db
from conftest import HOME_KEY, auth
from test_api import befriend, own

HERE = Path(__file__).parent / "contract"


def shape(v):
    if isinstance(v, dict):
        return {k: shape(x) for k, x in sorted(v.items())}
    if isinstance(v, list):
        return [shape(v[0])] if v else []
    return type(v).__name__


def test_contract_samples(client, mealie_fake, monkeypatch):
    import ambient
    monkeypatch.setattr(ambient, "count_upcoming", lambda url, days_ahead=30: 3)
    monkeypatch.setattr(ai, "grocery_list", lambda lines: ai.GroceryList(items=[
        ai.GroceryItem(name="עגבניות", quantity="4", category="Fruits & Vegetables")]))
    h, fh = auth("tok-alex"), auth("tok-friend")

    # a book with one of everything the app shows
    books.ensure_book(HOME_KEY, "household", "הבית")
    db.set_state("orphan_book", HOME_KEY)                 # before anything asks who has the panel
    r = own(mealie_fake, "Soup", tags=["ערב"], cats=["מרקים"], ingredients=["1 onion", "2 tomatoes"],
            steps=["Chop.", "Cook 20 minutes."])
    db.upsert_translation(r["slug"], "מרק", "בצל 1\nעגבניות 2", "קוצצים.\nמבשלים 20 דקות.", "2",
                          "20 דקות", r["updatedAt"])
    mealie_fake.set_nutrition(r["slug"], {"calories": 120, "protein": 3, "carbs": 18, "fat": 4,
                                          "fiber": 4, "sugar": 9, "sodium": 300})
    db.set_prices(r["id"], [{"line": "בצל 1", "price": 2.5}, {"line": "עגבניות 2", "price": None}])
    rid = r["id"]
    client.put(f"/api/v1/recipes/{rid}/rating", json={"stars": 4.5}, headers=h)
    client.put(f"/api/v1/recipes/{rid}/plan", headers=h)
    cid = client.post("/api/v1/collections", json={"title": "חורף"}, headers=h).json()["id"]
    client.put(f"/api/v1/collections/{cid}/recipes/{rid}", headers=h)
    client.post(f"/api/v1/recipes/{rid}/comments", json={"body": "פחות מלח"}, headers=auth("tok-avital"))
    befriend(client)
    assert client.post("/api/v1/books", json={"title": "משותף"}, headers=h).status_code in (200, 201)
    client.post(f"/api/v1/recipes/{rid}/send", json={"to": "friend", "note": "תנסו"}, headers=h)
    assert client.get("/api/v1/me", headers=h).json()["panel"] is True    # the panel is this book's
    assert client.post("/api/v1/calendars", json={"url": "https://cal.example/home.ics", "name": "בית"},
                       headers=h).status_code == 201
    assert client.post("/api/v1/quotes", json={"text": "לאט ובטוח"}, headers=h).status_code == 201
    client.get("/api/v1/me", headers=auth("tok-admin"))
    assert client.post("/api/v1/popups", headers=auth("tok-admin"), json={
        "title": "חג שמח", "body": "המטבח סגור ביום שישי.", "apps": ["recipe", "todo"],
        "start": "2000-01-01", "end": "2099-12-31"}).status_code == 201
    with db.get_conn() as conn:
        conn.execute("UPDATE popups SET image = %s", (b"GIF89a",))

    url = client.post(f"/api/v1/recipes/{rid}/shopping-list", json={"lines": ["4 עגבניות"]},
                      headers=h).json()["url"]
    [friend_item] = client.get("/api/v1/inbox", headers=fh).json()
    get = lambda path, hh=h: client.get(f"/api/v1{path}", headers=hh)
    answers = {
        "app-config": client.get("/api/v1/app-config"),
        "me": get("/me"),
        "recipes": get("/recipes"),
        "recipe": get(f"/recipes/{rid}"),
        "comments": get(f"/recipes/{rid}/comments"),
        "comments-sent": get(f"/recipes/{friend_item['recipeId']}/comments", fh),
        "tags": get("/tags"),
        "labels": get("/labels"),
        "cookbooks": get("/cookbooks"),
        "collections": get("/collections"),
        "friends": get("/friends?mates=1"),
        "inbox": get("/inbox", fh),
        "panel": get("/panel"),
        "calendars": get("/calendars"),
        "quotes": get("/quotes"),
        "admin-users": get("/admin/users", auth("tok-admin")),
        "notify": get("/me/notify"),
        "popups": client.get("/api/v1/popups?app=todo"),        # public, also for the to-do app
    }
    samples = {name: a.json() for name, a in answers.items()}
    assert all(a.status_code == 200 for a in answers.values()), \
        {n: a.status_code for n, a in answers.items() if a.status_code != 200}
    assert url.split("#")[0].endswith("/import")
    samples["import"] = json.loads(unquote(url.split("#", 1)[1]))

    update = os.environ.get("UPDATE_CONTRACT") == "1"
    HERE.mkdir(exist_ok=True)
    drift = []
    for name, sample in samples.items():
        path = HERE / f"{name}.json"
        if update or not path.exists():
            path.write_text(json.dumps(sample, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        elif shape(json.loads(path.read_text(encoding="utf-8"))) != shape(sample):
            drift.append(name)
    assert not drift, f"answers changed shape: {drift}; rerun with UPDATE_CONTRACT=1 if meant"
