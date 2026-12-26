"""Pop-ups: public read per app and day, admin-only writes."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from conftest import auth

A = auth("tok-admin")
TODAY = datetime.now(ZoneInfo("Asia/Jerusalem")).date()


def day(n):
    return (TODAY + timedelta(days=n)).isoformat()


def add(client, body="שלום", apps=("recipe", "todo"), start=0, end=0, title=""):
    r = client.post("/api/v1/popups", headers=A, json={
        "title": title, "body": body, "apps": list(apps), "start": day(start), "end": day(end)})
    assert r.status_code == 201, r.text
    return r.json()


def test_only_today_and_this_app_oldest_first_without_sign_in(client):
    add(client, "both, today", start=0, end=0)
    add(client, "recipe, since a week", apps=["recipe"], start=-7, end=3)
    add(client, "todo only", apps=["todo"], start=-1, end=1)
    add(client, "over", start=-5, end=-1)
    add(client, "not yet", start=1, end=5)
    got = client.get("/api/v1/popups?app=recipe").json()
    assert [p["body"] for p in got] == ["recipe, since a week", "both, today"]
    assert [p["body"] for p in client.get("/api/v1/popups?app=todo").json()] == ["todo only", "both, today"]
    assert client.get("/api/v1/popups?app=other").status_code == 422
    assert len(client.get("/api/v1/admin/popups", headers=A).json()) == 5


def test_writes_are_the_admins_only(client):
    p = add(client)
    alex = auth("tok-alex")
    body = {"body": "x", "apps": ["recipe"], "start": day(0), "end": day(0)}
    assert client.post("/api/v1/popups", headers=alex, json=body).status_code == 404
    assert client.patch(f"/api/v1/popups/{p['id']}", headers=alex, json=body).status_code == 404
    assert client.delete(f"/api/v1/popups/{p['id']}", headers=alex).status_code == 404
    assert client.get("/api/v1/admin/popups", headers=alex).status_code == 404
    assert client.post("/api/v1/popups", json=body).status_code == 401


def test_dates_required_and_in_order(client):
    base = {"body": "x", "apps": ["recipe"], "start": day(0), "end": day(0)}
    for bad in ({"start": None}, {"end": None}, {"end": day(-1)}, {"apps": []}, {"apps": ["web"]},
                {"body": "  "}):
        r = client.post("/api/v1/popups", headers=A, json={**base, **bad})
        assert r.status_code == 422, bad
    no_end = {k: v for k, v in base.items() if k != "end"}
    assert client.post("/api/v1/popups", headers=A, json=no_end).status_code == 422


def test_edit_and_delete(client):
    p = add(client, "old", title="כותרת")
    r = client.patch(f"/api/v1/popups/{p['id']}", headers=A, json={
        "title": "חדש", "body": "new", "apps": ["todo"], "start": day(0), "end": day(2)})
    assert r.json() == {"id": p["id"], "title": "חדש", "body": "new", "apps": ["todo"],
                        "start": day(0), "end": day(2), "image": None}
    assert client.get("/api/v1/popups?app=recipe").json() == []
    assert client.delete(f"/api/v1/popups/{p['id']}", headers=A).status_code == 200
    assert client.delete(f"/api/v1/popups/{p['id']}", headers=A).status_code == 404
    assert client.patch("/api/v1/popups/999", headers=A, json={
        "body": "x", "apps": ["todo"], "start": day(0), "end": day(0)}).status_code == 404
