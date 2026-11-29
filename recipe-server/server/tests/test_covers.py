"""A cookbook's own cover photo."""
import io
from urllib.parse import urlparse

from PIL import Image

from conftest import FRIENDS_KEY, auth
from test_api import own


def png(w=2000, h=1000) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (w, h), "orange").save(out, "PNG")
    return out.getvalue()


def test_a_chosen_cover_replaces_the_newest_recipe_and_can_be_reset(client, mealie_fake):
    h = auth("tok-alex")
    cid = client.post("/api/v1/collections", json={"title": "ארוחות"}, headers=h).json()["id"]
    soup = own(mealie_fake, "Soup")
    soup["image"] = "abc"
    rid = soup["id"]
    client.put(f"/api/v1/collections/{cid}/recipes/{rid}", headers=h)
    [c] = client.get("/api/v1/collections", headers=h).json()
    assert c["customCover"] is False and "/images/" in c["cover"]

    r = client.put(f"/api/v1/collections/{cid}/cover", headers=h,
                   files={"photo": ("cover.png", png(), "image/png")})
    assert r.status_code == 200
    [c] = client.get("/api/v1/collections", headers=h).json()
    assert c["customCover"] is True and c["cover"] == r.json()["cover"]
    u = urlparse(c["cover"])
    got = client.get(f"{u.path}?{u.query}")               # no token: the signature is enough
    assert got.status_code == 200 and got.headers["content-type"] == "image/webp"
    assert Image.open(io.BytesIO(got.content)).size == (800, 400)
    assert client.get(f"{u.path}?v=x&sig=y").status_code == 404

    assert client.delete(f"/api/v1/collections/{cid}/cover", headers=h).status_code == 204
    [c] = client.get("/api/v1/collections", headers=h).json()
    assert c["customCover"] is False and "/images/" in c["cover"]
    assert client.get(f"{u.path}?{u.query}").status_code == 404    # the old URL is gone


def test_only_a_real_photo_and_only_your_own_cookbook(client):
    h = auth("tok-alex")
    cid = client.post("/api/v1/collections", json={"title": "x"}, headers=h).json()["id"]
    bad = client.put(f"/api/v1/collections/{cid}/cover", headers=h,
                     files={"photo": ("a.png", b"not a picture", "image/png")})
    assert bad.status_code == 415
    other = client.put(f"/api/v1/collections/{cid}/cover", headers=auth("tok-friend", FRIENDS_KEY),
                       files={"photo": ("a.png", png(10, 10), "image/png")})
    assert other.status_code == 404
