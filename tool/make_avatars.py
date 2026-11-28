"""Draws assets/avatars/0.png … 11.png: twelve smiling foods on coloured
circles, everyone's default. 12.png … 18.png are pictures Alex supplied, not
drawn here. The to-do app ships the same files (copy them there).
Run: python tool/make_avatars.py"""
import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw

S = 4                      # supersampling
N = 256 * S
INK = (60, 36, 24)
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).parent.parent / "assets" / "avatars")


def u(v):
    return v * N / 256


def box(cx, cy, rx, ry):
    return [u(cx - rx), u(cy - ry), u(cx + rx), u(cy + ry)]


def face(d, cx, cy, k=1.0):
    for dx in (-14, 14):
        d.ellipse(box(cx + dx * k, cy, 5 * k, 6 * k), fill=INK)
        d.ellipse(box(cx + dx * k - 1.5 * k, cy - 2 * k, 1.8 * k, 1.8 * k), fill="white")
    d.arc(box(cx, cy + 6 * k, 11 * k, 9 * k), 20, 160, fill=INK, width=int(u(3.5 * k)))
    for dx in (-24, 24):        # cheeks
        d.ellipse(box(cx + dx * k, cy + 10 * k, 6 * k, 4 * k), fill=(255, 140, 140, 150))


def leaf(d, cx, cy, ang, length, width, color):
    a = math.radians(ang)
    tip = (cx + math.cos(a) * length, cy - math.sin(a) * length)
    n = (math.cos(a + math.pi / 2) * width, -math.sin(a + math.pi / 2) * width)
    mid = ((cx + tip[0]) / 2, (cy + tip[1]) / 2)
    d.polygon([(u(cx), u(cy)), (u(mid[0] + n[0]), u(mid[1] + n[1])), (u(tip[0]), u(tip[1])),
               (u(mid[0] - n[0]), u(mid[1] - n[1]))], fill=color)


GREEN, DARK_GREEN = (98, 160, 72), (62, 120, 50)


def tomato(d):
    d.ellipse(box(128, 140, 70, 62), fill=(226, 64, 50))
    for a in (60, 100, 140, 20, 160):
        leaf(d, 128, 82, a, 28, 7, GREEN)
    face(d, 128, 140)


def lemon(d):
    d.ellipse(box(128, 132, 78, 58), fill=(250, 214, 70))
    d.ellipse(box(204, 132, 10, 8), fill=(250, 214, 70))
    d.ellipse(box(52, 132, 10, 8), fill=(250, 214, 70))
    leaf(d, 140, 78, 60, 34, 10, GREEN)
    face(d, 128, 132)


def avocado(d):
    d.ellipse(box(128, 150, 64, 66), fill=(70, 120, 50))
    d.ellipse(box(128, 100, 44, 46), fill=(70, 120, 50))
    d.ellipse(box(128, 146, 54, 56), fill=(204, 226, 130))
    d.ellipse(box(128, 98, 34, 36), fill=(204, 226, 130))
    d.ellipse(box(128, 162, 24, 26), fill=(150, 96, 54))
    face(d, 128, 112, 0.85)


def carrot(d):
    d.polygon([(u(78), u(92)), (u(178), u(92)), (u(128), u(236))], fill=(240, 130, 40))
    d.ellipse(box(128, 96, 50, 16), fill=(240, 130, 40))
    for a in (70, 95, 120):
        leaf(d, 128, 84, a, 50, 9, GREEN)
    for y in (150, 180):
        d.line([u(112), u(y), u(124), u(y)], fill=(200, 100, 30), width=int(u(3)))
    face(d, 128, 118, 0.9)


def eggplant(d):
    d.ellipse(box(128, 150, 62, 74), fill=(110, 60, 140))
    d.ellipse(box(128, 92, 30, 14), fill=DARK_GREEN)
    d.rectangle(box(128, 70, 6, 16), fill=DARK_GREEN)
    face(d, 128, 150)


def strawberry(d):
    d.polygon([(u(60), u(100)), (u(196), u(100)), (u(128), u(232))], fill=(226, 52, 70))
    d.ellipse(box(128, 108, 70, 40), fill=(226, 52, 70))
    for a in (30, 70, 110, 150):
        leaf(d, 128, 76, a, 30, 9, GREEN)
    for x, y in ((90, 120), (166, 120), (110, 186), (146, 186), (128, 206), (80, 150), (176, 150)):
        d.ellipse(box(x, y, 2.5, 3.5), fill=(255, 226, 120))
    face(d, 128, 136)


def mushroom(d):
    d.rounded_rectangle(box(128, 176, 34, 46), radius=u(18), fill=(250, 236, 214))
    d.pieslice(box(128, 136, 86, 70), 180, 360, fill=(196, 72, 56))
    for x, y, r in ((96, 102, 10), (150, 92, 12), (178, 120, 8), (78, 126, 7)):
        d.ellipse(box(x, y, r, r), fill="white")
    face(d, 128, 172, 0.8)


def egg(d):
    d.ellipse(box(128, 136, 88, 74), fill="white")
    d.ellipse(box(128, 140, 42, 40), fill=(252, 190, 50))
    face(d, 128, 140, 0.8)


def onion(d):
    d.ellipse(box(128, 150, 68, 62), fill=(196, 120, 170))
    d.polygon([(u(104), u(100)), (u(152), u(100)), (u(128), u(54))], fill=(196, 120, 170))
    for dx in (-30, 0, 30):
        d.arc(box(128 + dx * 0.6, 150, 24 + abs(dx) * 0.6, 52), 215, 325, fill=(170, 90, 140), width=int(u(3)))
    leaf(d, 128, 60, 90, 22, 5, GREEN)
    face(d, 128, 156)


def pepper(d):
    d.ellipse(box(104, 150, 46, 60), fill=(240, 180, 40))
    d.ellipse(box(152, 150, 46, 60), fill=(240, 180, 40))
    d.ellipse(box(128, 146, 40, 58), fill=(250, 196, 60))
    d.rounded_rectangle(box(128, 86, 8, 18), radius=u(4), fill=DARK_GREEN)
    face(d, 128, 150)


def cupcake(d):
    d.polygon([(u(76), u(150)), (u(180), u(150)), (u(166), u(222)), (u(90), u(222))], fill=(120, 170, 220))
    for x in range(88, 180, 16):
        d.line([u(x), u(152), u(x + 4), u(220)], fill=(90, 140, 196), width=int(u(3)))
    for cx, cy, r in ((96, 140, 30), (160, 140, 30), (128, 118, 38)):
        d.ellipse(box(cx, cy, r, r * 0.8), fill=(255, 190, 210))
    d.ellipse(box(128, 74, 12, 12), fill=(226, 52, 70))
    face(d, 128, 126, 0.85)


def broccoli(d):
    d.polygon([(u(110), u(140)), (u(146), u(140)), (u(154), u(222)), (u(102), u(222))], fill=(150, 200, 110))
    for cx, cy, r in ((86, 120, 34), (170, 120, 34), (128, 92, 40), (110, 134, 30), (146, 134, 30)):
        d.ellipse(box(cx, cy, r, r), fill=GREEN)
    face(d, 128, 120, 0.9)


FOODS = [tomato, lemon, avocado, carrot, eggplant, strawberry,
         mushroom, egg, onion, pepper, cupcake, broccoli]
BACKS = [(255, 224, 214), (255, 246, 204), (226, 240, 210), (255, 232, 204), (236, 224, 246), (255, 222, 228),
         (246, 232, 220), (214, 234, 246), (246, 226, 240), (255, 238, 204), (222, 236, 250), (220, 240, 220)]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for i, (draw, back) in enumerate(zip(FOODS, BACKS)):
        im = Image.new("RGBA", (N, N), (0, 0, 0, 0))
        d = ImageDraw.Draw(im, "RGBA")
        d.ellipse([0, 0, N - 1, N - 1], fill=back)
        draw(d)
        mask = Image.new("L", (N, N), 0)
        ImageDraw.Draw(mask).ellipse([0, 0, N - 1, N - 1], fill=255)
        im.putalpha(Image.composite(im.getchannel("A"), mask, mask))
        im.resize((256, 256), Image.LANCZOS).save(OUT / f"{i}.png", optimize=True)


if __name__ == "__main__":
    main()
