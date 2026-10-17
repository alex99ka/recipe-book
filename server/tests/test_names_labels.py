"""The name you choose, the aliases you give friends, and every label (tags,
book names) in the app's language, translated once."""
import db
from conftest import FRIENDS_KEY, LANG_CALLS, auth, wait_for
from test_api import befriend, own
from test_push import sent  # noqa: F401  (fixture)


def lang(token, code):
    return {**auth(token), "X-Lang": code}


def names(client, token):
    return {f["uid"]: f["name"] for f in
            client.get("/api/v1/friends?mates=1", headers=auth(token)).json()}


def test_a_chosen_name_is_what_friends_see(client, mealie_fake):
    befriend(client)
    assert names(client, "tok-alex")["friend"] == "Friend"
    me = client.patch("/api/v1/me", json={"displayName": "  Chef   Dana "},
                      headers=auth("tok-friend")).json()
    assert me["displayName"] == "Chef Dana" and me["name"] == "Friend"
    assert names(client, "tok-alex")["friend"] == "Chef Dana"
    # and on what they send, and in comments
    r = own(mealie_fake, "Soup")
    db.upsert_translation("soup", "מרק", "", "", "", "", r["updatedAt"])
    client.post(f"/api/v1/recipes/{r['id']}/send", json={"to": "friend"}, headers=auth("tok-alex"))
    copy = client.get("/api/v1/inbox", headers=auth("tok-friend")).json()[0]["recipeId"]
    client.post(f"/api/v1/recipes/{copy}/comments", json={"body": "טעים"}, headers=auth("tok-friend"))
    c = client.get(f"/api/v1/recipes/{r['id']}/comments", headers=auth("tok-alex")).json()
    assert c["threads"][0]["friend"] == "Chef Dana"
    assert c["threads"][0]["comments"][0]["author"] == "Chef Dana"
    # '' goes back to the Google name
    client.patch("/api/v1/me", json={"displayName": ""}, headers=auth("tok-friend"))
    assert names(client, "tok-alex")["friend"] == "Friend"


def test_an_alias_is_mine_alone_and_beats_their_name(client, mealie_fake):
    befriend(client)
    client.patch("/api/v1/me", json={"displayName": "Chef Dana"}, headers=auth("tok-friend"))
    assert client.put("/api/v1/friends/friend/alias", json={"alias": "Mom"},
                      headers=auth("tok-alex")).status_code == 204
    me = {f["uid"]: f for f in client.get("/api/v1/friends", headers=auth("tok-alex")).json()}
    assert me["friend"]["name"] == "Mom" and me["friend"]["chosen"] == "Chef Dana"
    # the friend and alex's housemate still see the friend's own choice
    assert client.get("/api/v1/me", headers=auth("tok-friend")).json()["displayName"] == "Chef Dana"
    # what the friend sends comes "from Mom", for alex only
    r = own(mealie_fake, "Cake", key=FRIENDS_KEY)
    client.post(f"/api/v1/recipes/{r['id']}/send", json={"to": "alex"}, headers=auth("tok-friend"))
    assert client.get("/api/v1/inbox", headers=auth("tok-alex")).json()[0]["from"] == "Mom"
    # a housemate can have one too; a stranger can't
    assert client.put("/api/v1/friends/avital/alias", json={"alias": "אהובה"},
                      headers=auth("tok-alex")).status_code == 204
    assert names(client, "tok-alex")["avital"] == "אהובה"
    assert client.put("/api/v1/friends/stranger/alias", json={"alias": "x"},
                      headers=auth("tok-alex")).status_code == 404
    # '' takes it away
    client.put("/api/v1/friends/friend/alias", json={"alias": ""}, headers=auth("tok-alex"))
    assert names(client, "tok-alex")["friend"] == "Chef Dana"


def test_pushes_come_in_the_readers_language_and_with_their_alias(client, mealie_fake, sent):  # noqa: F811
    r = own(mealie_fake, "Soup")
    db.upsert_translation("soup", "מרק", "", "", "", "", r["updatedAt"])
    befriend(client)
    client.get("/api/v1/me", headers=lang("tok-friend", "ru"))        # the friend reads Russian
    client.put("/api/v1/friends/alex/alias", json={"alias": "Сын"}, headers=lang("tok-friend", "ru"))
    db.upsert_lang("soup", "ru", "Суп", __import__("api")._he_hash(db.get_translation("soup")))
    client.post(f"/api/v1/recipes/{r['id']}/send", json={"to": "friend"}, headers=auth("tok-alex"))
    assert wait_for(lambda: sent)
    assert sent == [("friend", "Рецепт от Сын", "Суп", {"inbox": "1"})]


def test_labels_translated_once_and_originals_kept(client, mealie_fake):
    own(mealie_fake, "Soup", tags=["מרקים"], cats=["Dinner"])
    client.post("/api/v1/collections", json={"title": "ארוחות שישי"}, headers=auth("tok-alex"))
    first = client.get("/api/v1/labels", headers=lang("tok-alex", "ru")).json()
    assert first == {}                                       # on their way
    assert wait_for(lambda: len(client.get("/api/v1/labels", headers=lang("tok-alex", "ru")).json()) >= 3)
    got = client.get("/api/v1/labels", headers=lang("tok-alex", "ru")).json()
    assert got["מרקים"] == "ru:מרקים" and got["Dinner"] == "ru:Dinner"
    assert got["ארוחות שישי"] == "ru:ארוחות שישי" and got["הבית"] == "ru:הבית"
    calls = len(LANG_CALLS)
    client.get("/api/v1/labels", headers=lang("tok-alex", "ru"))
    assert len(LANG_CALLS) == calls                          # kept, not asked again
    # the recipe itself still carries the original tag, for filtering and editing
    assert client.get("/api/v1/recipes", headers=lang("tok-alex", "ru")).json()[0]["tags"] == ["מרקים"]
    # in Hebrew only what is not Hebrew needs translating
    client.get("/api/v1/labels", headers=auth("tok-alex"))
    assert wait_for(lambda: "Dinner" in client.get("/api/v1/labels", headers=auth("tok-alex")).json())
    assert "מרקים" not in client.get("/api/v1/labels", headers=auth("tok-alex")).json()


def test_translate_longer_text_once(client):
    h = lang("tok-alex", "en")
    assert client.post("/api/v1/translate", json={"texts": ["תיקונים ושיפורים.", "v2 🙂"]},
                       headers=h).json() == {"תיקונים ושיפורים.": "en:תיקונים ושיפורים.", "v2 🙂": "v2 🙂"}
    n = len(LANG_CALLS)
    client.post("/api/v1/translate", json={"texts": ["תיקונים ושיפורים."]}, headers=h)
    assert len(LANG_CALLS) == n
