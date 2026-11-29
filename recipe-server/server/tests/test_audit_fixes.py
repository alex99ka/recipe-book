"""Translations follow the content, not Mealie's clock; a LAN delete leaves no trace."""
import ai
import app as web
import db
from conftest import auth, fake_translate
from test_api import own


def test_tags_or_a_photo_dont_cost_a_new_translation(client, mealie_fake, monkeypatch):
    calls = []
    monkeypatch.setattr(ai, "translate_to_hebrew", lambda *a, **kw: calls.append(1) or fake_translate(*a, **kw))
    r = own(mealie_fake, "Soup", ingredients=["1 onion"])
    web._ensure_translated("soup")
    assert len(calls) == 1
    r["updatedAt"] = "2026-02-02T00:00:00"          # tags, a photo: Mealie's clock moves
    web._ensure_translated("soup")
    assert len(calls) == 1
    r["recipeIngredient"] = [{"display": "2 onions"}]   # the text itself changed
    web._ensure_translated("soup")
    assert len(calls) == 2


def test_a_row_from_before_the_fingerprint_is_kept(client, mealie_fake, monkeypatch):
    r = own(mealie_fake, "Soup")
    db.upsert_translation("soup", "מרק", "", "", "", "", r["updatedAt"])
    monkeypatch.setattr(ai, "translate_to_hebrew", lambda *a, **kw: 1 / 0)
    assert web._ensure_translated("soup")["title_he"] == "מרק"
    assert db.get_translation("soup")["source_updated_at"].startswith("content:")


def test_deleting_on_the_lan_page_empties_its_cookbooks(client, mealie_fake):
    h = auth("tok-alex")
    cid = client.post("/api/v1/collections", json={"title": "x"}, headers=h).json()["id"]
    rid = own(mealie_fake, "Soup")["id"]
    client.put(f"/api/v1/collections/{cid}/recipes/{rid}", headers=h)
    assert client.post("/delete/soup", follow_redirects=False).status_code == 303
    [c] = client.get("/api/v1/collections", headers=h).json()
    assert c["count"] == 0
