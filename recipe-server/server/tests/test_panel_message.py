"""A message from the app (text or a photo) on the panel for N seconds, then back."""
from io import BytesIO

from PIL import Image

import db
import render
from conftest import HOME_KEY, auth


def _jpeg(w, h):
    out = BytesIO()
    Image.new("RGB", (w, h), (200, 30, 30)).save(out, "JPEG")
    return out.getvalue()


def test_a_photo_becomes_a_black_and_white_panel_screen():
    whole = Image.open(BytesIO(render.render_photo_png(_jpeg(1200, 1600))))  # portrait: white bars
    assert whole.size == (800, 480)
    assert set(whole.convert("L").getdata()) <= {0, 255}
    assert whole.getpixel((5, 240)) == 255 and whole.getpixel((400, 240)) == 0   # bar, photo
    filled = Image.open(BytesIO(render.render_photo_png(_jpeg(1200, 1600), fill=True)))     # cropped: no bars
    assert 0 in filled.crop((0, 200, 10, 280)).getdata()


def test_a_plain_background_is_trimmed_and_heic_reads():
    img = Image.new("RGB", (1000, 2000), (245, 245, 245))      # a dog low on a white page
    img.paste((20, 20, 20), (300, 1400, 700, 1900))
    out = BytesIO()
    img.save(out, "JPEG")
    shown = Image.open(BytesIO(render.render_photo_png(out.getvalue()))).convert("L")
    dark = shown.point(lambda v: 255 - v).getbbox()
    assert dark[3] - dark[1] > 350                              # fills the height, not a sliver
    assert 255 in shown.getdata() and shown.getpixel((10, 10)) == 255   # background stays clean
    import pillow_heif
    heic = BytesIO()
    pillow_heif.from_pillow(Image.new("RGB", (64, 64), (0, 0, 0))).save(heic)
    assert Image.open(BytesIO(render.render_photo_png(heic.getvalue()))).size == (800, 480)


def test_the_chosen_crop_shows_and_past_the_edge_is_white(monkeypatch):
    img = Image.new("L", (1000, 600), 255)
    img.paste(0, (0, 0, 500, 600))                               # left half black
    out = BytesIO()
    img.save(out, "PNG")
    left = Image.open(BytesIO(render.render_photo_png(out.getvalue(), crop=(0, 0, 0.5, 0.5))))
    assert set(left.getdata()) == {0}                            # only the black part
    edge = Image.open(BytesIO(render.render_photo_png(out.getvalue(), crop=(-0.5, 0, 1, 1))))
    assert edge.getpixel((100, 240)) == 255 and edge.getpixel((600, 240)) == 0   # white past the edge

    import cutout                                                # the model is not run here
    monkeypatch.setattr(cutout, "subject_mask", lambda im: Image.new("L", im.size, 0))
    gone = Image.open(BytesIO(render.render_photo_png(out.getvalue(), crop=(0, 0, 0.5, 0.5), nobg=True)))
    assert set(gone.getdata()) == {255}                          # all background: white

    keep = BytesIO()                                             # fixed by hand: keep it all
    Image.new("L", (100, 60), 255).save(keep, "PNG")
    kept = Image.open(BytesIO(render.render_photo_png(out.getvalue(), crop=(0, 0, 0.5, 0.5),
                                                      nobg=True, mask=keep.getvalue())))
    assert set(kept.getdata()) == {0}                            # the hand's mask wins
    small = Image.open(BytesIO(render.subject_mask_png(out.getvalue())))
    assert small.size == (1000, 600) and small.mode == "L"      # under 1024: as is


def test_the_mask_route_gives_the_models_guess(client, monkeypatch):
    import cutout
    monkeypatch.setattr(cutout, "subject_mask", lambda im: Image.new("L", im.size, 255))
    db.set_state("orphan_book", HOME_KEY)
    r = client.post("/api/v1/panel/message/mask", files={"photo": ("a.jpg", _jpeg(2048, 1024), "image/jpeg")},
                    headers=auth("tok-alex"))
    assert r.status_code == 200 and Image.open(BytesIO(r.content)).size == (1024, 512)
    assert client.post("/api/v1/panel/message/mask", files={"photo": ("a.heic", b"nope", "image/heic")},
                       headers=auth("tok-alex")).status_code == 415


def test_a_message_shows_for_its_seconds_then_the_old_screen(client, monkeypatch):
    import app as web
    seen = {}
    monkeypatch.setattr(render, "render_message_png",
                        lambda text, **kw: seen.update(kw) or b"MSG:" + text.encode())
    monkeypatch.setattr(web, "_idle_png", lambda battery_mv=None: b"IDLE")
    db.set_state("orphan_book", HOME_KEY)
    h = auth("tok-alex")
    send = lambda **kw: client.post("/api/v1/panel/message", data=kw, headers=h)  # noqa: E731

    assert send(seconds=3, text="x").status_code == 422           # too short
    assert send(seconds=90000, text="x").status_code == 422       # over a day
    assert send(seconds=30, text="  ").status_code == 422         # nothing to show
    assert client.post("/api/v1/panel/message", data={"seconds": 30},
                       files={"photo": ("a.heic", b"not an image", "image/heic")},
                       headers=h).status_code == 415
    assert client.post("/api/v1/panel/message", data={"seconds": 30, "text": "x"},
                       headers=auth("tok-friend")).status_code == 404       # not their panel

    assert send(seconds=30, text="x", font="comic").status_code == 422     # no such font
    assert send(seconds=30, text="x", size=500).status_code == 422
    for bad in ("1,2,3", "0,0,nan,1", "0,0,0,1", "a,b,c,d", "0,0,99,1"):
        assert send(seconds=30, text="x", crop=bad).status_code == 422, bad
    r = client.post("/api/v1/panel/message/preview", data={"text": "שלום", "font": "rubik", "size": 60,
                                                          "bold": "false"}, headers=h)
    assert r.content == "MSG:שלום".encode() and seen == {"font": "rubik", "size": 60, "bold": False}
    assert client.get("/api/v1/panel", headers=h).json()["message"]["state"] == ""   # a preview sends nothing

    # The calendar was on, recently touched: after the message, the calendar again.
    db.set_states({"showing": "idle", "force_idle": "", "last_press_at": ""})
    assert send(seconds=30, text="ארוחה!").status_code == 204
    assert client.get("/api/v1/panel", headers=h).json()["message"]["state"] == "queued"
    assert client.get("/device/wake?v=2&cause=timer").text != "message.png:30"   # old firmware: never
    assert client.get("/device/wake?v=3&cause=timer").text == "message.png:30"
    assert client.get("/device/message.png").content == "MSG:ארוחה!".encode()
    shown = client.get("/api/v1/panel", headers=h).json()["message"]
    assert shown["state"] == "shown" and shown["until"]
    assert client.get("/device/wake?v=3&cause=timer").text == "back.png"
    assert client.get("/device/back.png").content == b"IDLE"
    assert client.get("/api/v1/panel", headers=h).json()["message"]["state"] == ""

    # A recipe page was on: a button dismisses the photo, and the same page comes back.
    db.set_states({"showing": "recipe", "page_slug": "soup", "page_index": 1})
    monkeypatch.setattr(web, "_idle_due", lambda: False)
    monkeypatch.setattr(web, "_cached", lambda slug, low: True)
    monkeypatch.setattr(web, "_get_device_pages", lambda slug, low: [b"P0", b"P1", b"P2"])
    r = client.post("/api/v1/panel/message", data={"seconds": 120},
                    files={"photo": ("p.jpg", _jpeg(640, 480), "image/jpeg")}, headers=h)
    assert r.status_code == 204
    assert client.get("/device/wake?v=3&cause=load").text == "message.png:120"
    assert client.get("/device/message.png").content.startswith(b"\x89PNG")
    assert client.get("/device/wake?v=3&cause=next").text == "back.png"
    assert client.get("/device/back.png").content == b"P1"

    # ...unless it has gone untouched for idle_after meanwhile: then the calendar.
    send(seconds=60, text="x")
    client.get("/device/wake?v=3&cause=timer"), client.get("/device/message.png")
    monkeypatch.setattr(web, "_idle_due", lambda: True)
    assert client.get("/device/wake?v=3&cause=timer").text == "back.png"
    assert client.get("/device/back.png").content == b"IDLE"

    # A queued one can be taken back.
    send(seconds=60, text="x")
    assert client.delete("/api/v1/panel/message", headers=h).status_code == 204
    assert client.get("/device/wake?v=3&cause=load").text == "load.png"
