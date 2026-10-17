"""The admin screen: every account, and blocking one."""
from conftest import auth
from test_api import own


def test_only_the_admin_sees_the_users(client, mealie_fake):
    own(mealie_fake, "Soup")
    for t in ("tok-alex", "tok-stranger"):
        client.get("/api/v1/me", headers=auth(t))
    assert client.get("/api/v1/admin/users", headers=auth("tok-alex")).status_code == 404
    users = {u["email"]: u for u in client.get("/api/v1/admin/users", headers=auth("tok-admin")).json()}
    assert users["alex@example.com"]["books"] == [{"title": "הבית", "recipes": 1, "createdThisMonth": 0}]
    assert users["s@example.com"]["books"] == [{"title": "ספר אישי", "recipes": 0, "createdThisMonth": 0}]
    assert users["admin@example.com"]["admin"] is True


def test_a_blocked_account_is_refused_until_unblocked(client):
    client.get("/api/v1/me", headers=auth("tok-stranger"))
    a = auth("tok-admin")
    assert client.put("/api/v1/admin/users/stranger/blocked", json={"blocked": True}, headers=a).status_code == 204
    r = client.get("/api/v1/me", headers=auth("tok-stranger"))
    assert r.status_code == 403 and r.json()["error"] == "blocked"
    client.put("/api/v1/admin/users/stranger/blocked", json={"blocked": False}, headers=a)
    assert client.get("/api/v1/me", headers=auth("tok-stranger")).status_code == 200
    # the admin can't lock themselves out, and only the admin may block
    assert client.put("/api/v1/admin/users/admin/blocked", json={"blocked": True}, headers=a).status_code == 422
    assert client.put("/api/v1/admin/users/nobody/blocked", json={"blocked": True}, headers=a).status_code == 404
    assert client.put("/api/v1/admin/users/stranger/blocked", json={"blocked": True},
                      headers=auth("tok-alex")).status_code == 404
