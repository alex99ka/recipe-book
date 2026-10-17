"""One set of friends for both apps: the Firestore mirror, and befriending
through a to-do list invite."""
import accounts
import books
from conftest import FIRESTORE, auth, wait_for
from test_api import befriend


def joined(invite_id="inv1", by="alex", member="friend", kind="list"):
    """`member` joined `by`'s list through invite_id."""
    FIRESTORE["invites"][invite_id] = {"kind": kind, "createdBy": by, "targetId": "L1"}
    FIRESTORE["lists"]["L1"] = {"memberUids": [by, member]}


def from_invite(client, token="tok-friend", invite_id="inv1"):
    return client.post("/api/v1/friends/from-invite", json={"inviteId": invite_id},
                       headers=auth(token))


def test_accept_and_unfriend_are_mirrored_for_both(client):
    befriend(client)
    assert wait_for(lambda: FIRESTORE["friends"] == {"alex": {"friend": {"name": "Friend"}},
                                                     "friend": {"alex": {"name": "Alex"}}})
    assert client.delete("/api/v1/friends/friend", headers=auth("tok-alex")).status_code == 204
    assert wait_for(lambda: FIRESTORE["friends"] == {"alex": {}, "friend": {}})


def test_a_firestore_failure_never_fails_the_request(client, monkeypatch):
    tried = []

    def down(uid, people):
        tried.append(uid)
        raise RuntimeError("quota")
    monkeypatch.setattr(accounts, "write_friends", down)
    befriend(client)                                     # asserts 200
    assert books.are_friends("alex", "friend")
    client.delete("/api/v1/friends/friend", headers=auth("tok-alex"))
    assert wait_for(lambda: len(tried) == 4)             # both people, twice
    # the startup backfill writes everyone once Firestore is back, also those
    # whose last friend went while it was down
    monkeypatch.undo()
    books.mirror_all_friends()
    assert FIRESTORE["friends"] == {"alex": {}, "friend": {}}


def test_joining_a_list_makes_friends_and_lets_a_newcomer_in(client):
    # stranger is in no household and was never invited to the recipe book
    assert client.get("/api/v1/me", headers=auth("tok-stranger")).status_code == 403
    client.get("/api/v1/me", headers=auth("tok-alex"))
    joined(by="alex", member="stranger")
    r = from_invite(client, "tok-stranger")
    assert r.status_code == 200 and r.json() == {"uid": "alex", "name": "Alex"}
    assert books.are_friends("alex", "stranger")
    assert client.get("/api/v1/me", headers=auth("tok-stranger")).status_code == 200
    assert wait_for(lambda: FIRESTORE["friends"].get("alex") == {"stranger": {"name": "Stranger"}})
    # twice is fine
    assert from_invite(client, "tok-stranger").status_code == 200


def test_an_inviter_who_never_opened_the_recipe_book(client):
    joined(by="todo", member="friend")
    r = from_invite(client)
    assert r.status_code == 200 and r.json() == {"uid": "todo", "name": "Todo Only"}
    assert books.user("todo")["email"] == "todo@example.com"
    assert wait_for(lambda: FIRESTORE["friends"].get("friend") == {"todo": {"name": "Todo Only"}})


def test_refused_invites(client):
    assert from_invite(client, invite_id="nope").status_code == 404
    joined(kind="household")
    assert from_invite(client).json()["error"] == "invite_invalid"
    joined(member="someone-else")                        # the caller never joined
    assert from_invite(client).status_code == 404
    assert client.post("/api/v1/friends/from-invite", json={"inviteId": "inv1"}).status_code == 401
    assert not books.are_friends("alex", "friend")
    assert FIRESTORE["friends"] == {}


def test_own_and_household_invites_change_nothing(client):
    joined(by="alex", member="alex")
    assert from_invite(client, "tok-alex").status_code == 200
    joined(by="alex", member="avital")
    assert from_invite(client, "tok-avital").status_code == 200
    assert not books.are_friends("alex", "avital") and FIRESTORE["friends"] == {}


def test_friends_lists_the_household_only_when_asked(client):
    befriend(client)
    h = auth("tok-alex")
    client.get("/api/v1/me", headers=auth("tok-avital"))
    assert client.get("/api/v1/friends", headers=h).json() == [{"uid": "friend", "name": "Friend"}]
    assert client.get("/api/v1/friends?mates=1", headers=h).json() == [
        {"uid": "friend", "name": "Friend"}, {"uid": "avital", "name": "Avital", "mate": True}]


def test_cors_allows_the_todo_web_app(client):
    for origin in ["https://alex-todo-shopping.web.app",
                   "https://alex-todo-shopping--pr-12-abc.web.app"]:
        r = client.options("/api/v1/friends/from-invite", headers={
            "Origin": origin, "Access-Control-Request-Method": "POST"})
        assert r.headers.get("access-control-allow-origin") == origin
    r = client.options("/api/v1/friends/x", headers={
        "Origin": "https://evil.web.app", "Access-Control-Request-Method": "DELETE"})
    assert "access-control-allow-origin" not in r.headers
