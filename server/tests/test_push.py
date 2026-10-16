"""Pushes: who gets which, the per-type switches, and dead tokens."""
import pytest

import db
import push
from conftest import auth, wait_for
from test_api import befriend, own

TOKENS = {"alex": "a" * 30, "avital": "v" * 30, "friend": "f" * 30}


@pytest.fixture
def sent(client, monkeypatch):
    """Every push FCM would have sent, as (owner of the token, title, body, data)."""
    out = []
    owner = {t: u for u, t in TOKENS.items()}

    def fcm(tokens, title, body, data):
        out.extend((owner[t], title, body, data) for t in tokens)
        return []
    monkeypatch.setattr(push, "_fcm", fcm)
    for uid, token in TOKENS.items():
        assert client.put("/api/v1/me/push", json={"token": token},
                          headers=auth(f"tok-{uid}")).status_code == 204
    return out


def test_switches_default_on_and_only_known_types(client):
    h = auth("tok-alex")
    assert client.get("/api/v1/me/notify", headers=h).json() == \
        {"inbox": True, "comments": True, "translated": True}
    r = client.patch("/api/v1/me/notify", json={"comments": False}, headers=h)
    assert r.json() == {"inbox": True, "comments": False, "translated": True}
    assert client.patch("/api/v1/me/notify", json={"spam": True}, headers=h).status_code == 422
    assert client.put("/api/v1/me/push", json={"token": "short"}, headers=h).status_code == 422


def test_send_and_comments_reach_the_right_people(client, mealie_fake, sent):
    r = own(mealie_fake, "Soup")
    src = r["id"]
    db.upsert_translation("soup", "מרק", "", "", "", "", r["updatedAt"])
    befriend(client)
    client.post(f"/api/v1/recipes/{src}/send", json={"to": "friend", "note": "נסו"},
                headers=auth("tok-alex"))
    assert wait_for(lambda: sent)
    assert sent == [("friend", "מתכון מAlex", "מרק: נסו", {"inbox": "1"})]
    sent.clear()

    # avital mutes comments; the friend's reply on the copy reaches alex, on the original
    client.patch("/api/v1/me/notify", json={"comments": False}, headers=auth("tok-avital"))
    copy = client.get("/api/v1/inbox", headers=auth("tok-friend")).json()[0]["recipeId"]
    client.post(f"/api/v1/recipes/{copy}/comments", json={"body": "יצא מעולה"},
                headers=auth("tok-friend"))
    assert wait_for(lambda: sent)
    assert sent == [("alex", "Friend על מרק", "יצא מעולה", {"recipe": src, "title": "מרק"})]
    sent.clear()

    # alex answers in the thread: the friend gets it on the copy, alex nothing
    client.post(f"/api/v1/recipes/{src}/comments", json={"body": "שמח", "thread": copy},
                headers=auth("tok-alex"))
    assert wait_for(lambda: sent)
    assert [(u, d["recipe"]) for u, _, _, d in sent] == [("friend", copy)]


def test_a_new_recipe_tells_its_creator_when_its_hebrew_is_ready(client, sent):
    r = client.post("/api/v1/recipes", json={"url": "https://site.example/stew"},
                    headers=auth("tok-avital"))
    assert wait_for(lambda: sent)
    [(uid, title, body, data)] = sent
    assert uid == "avital" and title == "המתכון מוכן בעברית"
    assert data["recipe"] == r.json()["id"] and body == data["title"]


def test_dead_tokens_are_dropped_and_signing_out_forgets_the_device(client, monkeypatch):
    h = auth("tok-alex")
    client.get("/api/v1/me", headers=h)
    client.put("/api/v1/me/push", json={"token": TOKENS["alex"]}, headers=h)
    monkeypatch.setattr(push, "_fcm", lambda tokens, *a: tokens)   # all gone
    push._deliver({"alex"}, "inbox", "t", "b", {})
    assert push._tokens({"alex"}, "inbox") == []
    client.put("/api/v1/me/push", json={"token": TOKENS["alex"]}, headers=h)
    assert client.post("/api/v1/me/push/forget", json={"token": TOKENS["alex"]},
                       headers=h).status_code == 204
    assert push._tokens({"alex"}, "inbox") == []
