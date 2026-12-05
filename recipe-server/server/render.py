"""Renders a recipe (Hebrew, RTL) to an 800x480 1-bit bitmap for the e-ink panel.

Uses a real browser engine (Playwright/Chromium) so Hebrew RTL text layout is
handled correctly, instead of hand-rolling bitmap fonts on the device.
"""
import base64
import functools
import os
from datetime import datetime
from io import BytesIO
from pathlib import Path
from zoneinfo import ZoneInfo

from jinja2 import Environment, FileSystemLoader

import fonts
import netguard
import scaling
from PIL import Image, ImageChops, ImageFilter, ImageOps
from pillow_heif import register_heif_opener

register_heif_opener()    # phones save HEIC
from playwright.sync_api import sync_playwright

BASE_DIR = Path(__file__).parent
TEMPLATES_DIR = BASE_DIR / "templates"
FONTS_DIR = BASE_DIR / "static" / "fonts"

PANEL_WIDTH = 800
PANEL_HEIGHT = 480

_env = Environment(loader=FileSystemLoader(TEMPLATES_DIR))


@functools.lru_cache(maxsize=32)
def _font_src(path: str) -> str:
    """A font file as a data: URL. Chromium won't load file:// fonts into a
    set_content page (about:blank), so every screen used to fall back to a
    system font whatever the font setting said."""
    try:
        return "data:font/ttf;base64," + base64.b64encode(Path(path).read_bytes()).decode("ascii")
    except OSError:
        return ""          # the browser's own font, as before


_env.filters["font_src"] = lambda path: _font_src(str(path)) if path else ""


def _style(style: dict | None) -> dict:
    """Font family + size multiplier for a render, with defaults filled in."""
    style = style or {}
    font = fonts.resolve(style.get("font", fonts.DEFAULT_FONT))
    # The app's screen settings (app.DISPLAY); missing keys look as the panel always did.
    display = {"layout": "columns", "spacing": "normal", "meta": "on", "numbers": "on",
               "weather": "on", "battery": "on", **(style.get("display") or {})}
    return {"font": font, "scale": fonts.scale_factor(style.get("scale", fonts.DEFAULT_SCALE)),
            "display": display,
            "line_height": {"compact": 1.3, "airy": 1.75}.get(display["spacing"], 1.5)}


def _render_html(recipe: dict, low_battery: bool = False, style: dict | None = None,
                 scale: int = 1) -> str:
    """Renders the Hebrew version of the recipe — this is what the e-ink device shows."""
    st = _style(style)
    template = _env.get_template("recipe_render.html")
    return template.render(
        title=recipe["title_he"],
        servings=scaling.scale_servings(recipe["servings"], scale),
        time_minutes=recipe["time_minutes"],
        qty_scale="" if scale == 1 else scaling.factor_label(scale),  # `scale` is the font size
        ingredients=scaling.scale_ingredients(
            [line for line in recipe["ingredients_he"].splitlines() if line.strip()], scale),
        steps=[line for line in recipe["steps_he"].splitlines() if line.strip()],
        low_battery=low_battery,
        font_regular=st["font"]["regular"],
        font_bold=st["font"]["bold"],
        font_variable=st["font"]["variable"],
        scale=st["scale"],
        display=st["display"],
        line_height=st["line_height"],
    )


def render_recipe_png(recipe: dict, low_battery: bool = False, style: dict | None = None,
                      scale: int = 1) -> bytes:
    """Render a recipe to a plain (grayscale, not yet dithered) PNG — used for browser preview."""
    html = _render_html(recipe, low_battery=low_battery, style=style, scale=scale)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": PANEL_WIDTH, "height": PANEL_HEIGHT})
        page.set_content(html, wait_until="networkidle")
        png_bytes = page.screenshot()
        browser.close()
    return png_bytes


_IDLE_DAYS = ["יום שני", "יום שלישי", "יום רביעי", "יום חמישי",
              "יום שישי", "שבת", "יום ראשון"]


def _local_now() -> datetime:
    """What day it is where the panel hangs, not where the container thinks.

    The container runs on UTC. `datetime.now()` therefore disagreed with the
    calendar columns — which have always used the configured timezone — for the
    three hours between midnight in Israel and midnight UTC, so the header read
    "Friday 18 September" above a column headed "today, 19/09". Same env var as
    ambient.py, so there is one answer to "what day is it" on this panel.
    """
    return datetime.now(ZoneInfo(os.environ.get("WEATHER_TZ", "Asia/Jerusalem")))


_IDLE_MONTHS = ["ינואר", "פברואר", "מרץ", "אפריל", "מאי", "יוני", "יולי",
                "אוגוסט", "ספטמבר", "אוקטובר", "נובמבר", "דצמבר"]


def render_idle_png(weather: dict, events: list, battery=None,
                    now=None, style: dict | None = None, days=None,
                    calendars=None, quote: str = "") -> bytes:
    """The idle screen: date (and the day's quote), weather and calendar.

    Shown when the panel has been untouched for a while, so the kitchen has
    something useful on it rather than a stale recipe.
    """
    now = now or _local_now()
    st = _style(style)
    html = _env.get_template("idle.html").render(
        date_label=f"{_IDLE_DAYS[now.weekday()]}, {now.day} ב{_IDLE_MONTHS[now.month - 1]}",
        weather=weather or {},
        events=events or [],
        days=days or [],
        calendars=calendars or [],
        quote=quote,
        battery=battery if st["display"]["battery"] == "on" else None,
        show_weather=st["display"]["weather"] == "on",
        font_regular=st["font"]["regular"],
        font_bold=st["font"]["bold"],
        font_variable=st["font"]["variable"],
    )
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            page = browser.new_page(viewport={"width": PANEL_WIDTH, "height": PANEL_HEIGHT})
            page.set_content(html, wait_until="networkidle")
            return _to_device_png(page.screenshot())
        finally:
            browser.close()


def render_error_png(title: str, detail: str, fix: str = "",
                     footer: str = "", style: dict | None = None, qr: str = "") -> bytes:
    """A screen that says what went wrong.

    Until now every failure left the panel showing whatever it had last drawn,
    which made four completely unrelated faults — a flipped ribbon, a render
    timeout, a font-size race, and an out-of-memory decode — produce exactly one
    symptom: "I pressed the button and nothing happened". A panel that names the
    failure turns that into a glance.
    """
    st = _style(style)
    html = _env.get_template("error.html").render(
        title=title, detail=detail, fix=fix, qr=qr,
        footer=footer or "ספר המתכונים",
        font_regular=st["font"]["regular"],
        font_bold=st["font"]["bold"],
        font_variable=st["font"]["variable"],
    )
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            page = browser.new_page(viewport={"width": PANEL_WIDTH, "height": PANEL_HEIGHT})
            page.set_content(html, wait_until="networkidle")
            return _to_device_png(page.screenshot())
        finally:
            browser.close()


def render_message_png(text: str, font: str = "", size: int = 0, bold: bool = True) -> bytes:
    """A message from the app: the text alone in `font` (a fonts.FONTS key), at
    `size` px, or smaller if it doesn't fit (0: as large as fits)."""
    f = fonts.resolve(font or fonts.DEFAULT_FONT)
    html = _env.get_template("message.html").render(
        text=text, font_regular=f["regular"], font_bold=f["bold"], font_variable=f["variable"],
        size=size or 150, weight=700 if bold else 400)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            page = browser.new_page(viewport={"width": PANEL_WIDTH, "height": PANEL_HEIGHT})
            page.set_content(html, wait_until="networkidle")
            page.evaluate("document.fonts.ready.then(fit)")
            return _to_device_png(page.screenshot())
        finally:
            browser.close()


def render_photo_png(data: bytes, fill: bool = False, crop: tuple | None = None,
                     nobg: bool = False, mask: bytes | None = None) -> bytes:
    """A photo from the app, for a black-and-white 800x480 panel: turned the way
    the camera held it (with `nobg` or a hand-fixed `mask` its background
    made white). `crop`
    (x, y, w, h as fractions, chosen in the app; past an edge is white) is
    what shows; without it a plain background around the subject is trimmed,
    then it is cropped to fill the screen (`fill`) or fitted whole with white
    bars. Contrast stretched, near-white made paper-white (no stray dots),
    dithered like every other screen. JPEG, PNG, WebP, GIF, BMP, HEIC/HEIF."""
    img = _upright_grey(data, nobg, mask)
    size = (PANEL_WIDTH, PANEL_HEIGHT)
    if crop:
        x, y, w, h = crop
        W, H = img.size
        k = min(PANEL_WIDTH / (w * W), PANEL_HEIGHT / (h * H))    # photo px -> screen px
        part = Image.new("L", (max(round(w * W * k), 1), max(round(h * H * k), 1)), 255)
        inside = (max(x, 0) * W, max(y, 0) * H, min(x + w, 1) * W, min(y + h, 1) * H)
        if inside[2] - inside[0] >= 1 and inside[3] - inside[1] >= 1:
            piece = img.crop(tuple(round(v) for v in inside))
            piece = piece.resize((max(round(piece.width * k), 1), max(round(piece.height * k), 1)),
                                 Image.LANCZOS)
            part.paste(piece, (round((inside[0] - x * W) * k), round((inside[1] - y * H) * k)))
        img = ImageOps.fit(part, size, Image.LANCZOS)
    else:
        img = _trim_plain_border(img)
        if fill:    # a tall picture keeps its top: faces sit high
            img = ImageOps.fit(img, size, Image.LANCZOS,
                               centering=(0.5, 0.3 if img.height > img.width else 0.5))
        else:
            img = ImageOps.contain(img, size, Image.LANCZOS)
    img = ImageOps.autocontrast(img, cutoff=1).point(lambda v: 255 if v >= 235 else v)
    canvas = Image.new("L", size, 255)
    canvas.paste(img, ((PANEL_WIDTH - img.width) // 2, (PANEL_HEIGHT - img.height) // 2))
    out = BytesIO()
    canvas.save(out, format="PNG")
    return _to_device_png(out.getvalue())


def _upright_grey(data: bytes, nobg: bool, mask: bytes | None = None) -> Image.Image:
    """The photo upright and grey, transparent areas white; its background
    white too with a `mask` (any image, white = keep, fixed by hand in the
    app) or with `nobg` (the model's own mask)."""
    img = _upright(data)
    if mask:
        m = Image.open(BytesIO(mask)).convert("L").resize(img.size, Image.LANCZOS)
    elif nobg:
        m = subject_mask(data)
    else:
        return img.convert("L")
    m = m.filter(ImageFilter.GaussianBlur(max(img.size) / 800))    # a soft edge, not a jagged one
    return Image.composite(img, Image.new("RGB", img.size, "white"), m).convert("L")


@functools.lru_cache(maxsize=4)
def _upright(data: bytes) -> Image.Image:
    """The photo turned the way the camera held it, RGB, transparent areas white,
    at most 2048 px a side (the panel is 800 wide, the mask editor 1024; kept in a
    cache, so a 24 MP photo would hold ~70 MB on a 4 GB Pi). Callers must not
    change the image it returns."""
    img = ImageOps.exif_transpose(Image.open(BytesIO(data)))
    if img.mode in ("RGBA", "LA", "P", "PA"):    # transparent areas go white, not black
        img = img.convert("RGBA")
        img = Image.alpha_composite(Image.new("RGBA", img.size, "white"), img)
    img = img.convert("RGB")
    img.thumbnail((2048, 2048), Image.LANCZOS)
    return img


@functools.lru_cache(maxsize=4)    # mask, preview, then send: the model runs once
def subject_mask(data: bytes) -> Image.Image:
    """The model's guess at the subject of the photo: L, its size, 255 = keep."""
    import cutout
    return cutout.subject_mask(_upright(data))


def subject_mask_png(data: bytes) -> bytes:
    """subject_mask for the app to fix by hand: at most 1024 px on a side."""
    m = subject_mask(data).copy()
    m.thumbnail((1024, 1024), Image.LANCZOS)
    out = BytesIO()
    m.save(out, format="PNG")
    return out.getvalue()


def _trim_plain_border(img: Image.Image) -> Image.Image:
    """Crop away an even background (the corner's shade, +-24) around the
    subject, keeping a 3% margin; the picture as is if nothing is plain."""
    bg = Image.new("L", img.size, img.getpixel((0, 0)))
    box = ImageChops.difference(img, bg).point(lambda v: 255 if v > 24 else 0).getbbox()
    if not box:
        return img
    m = round(0.03 * max(img.size))
    return img.crop((max(box[0] - m, 0), max(box[1] - m, 0),
                     min(box[2] + m, img.width), min(box[3] + m, img.height)))


def fetch_page_text(url: str) -> str:
    """Visible text of a web page, via the browser we already ship.

    Used as a fallback when Mealie's scraper can't read a site: many recipe
    pages either omit recipe metadata or render entirely in JavaScript, both of
    which defeat a plain HTML scrape but not a real browser.
    """
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 2000})
            # Every request, redirects and subresources too: never this server or the home network.
            page.route("**/*", lambda route: route.continue_() if netguard.public_url(route.request.url)
                       else route.abort())
            page.goto(url, wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(1500)  # let late-loading recipe content settle
            return page.evaluate("() => document.body.innerText")
        finally:
            browser.close()


def _lines(value: str) -> list[str]:
    return [line for line in (value or "").splitlines() if line.strip()]


def _meta_line(recipe, scale: int = 1, style=None) -> str:
    parts = []
    if _style(style)["display"]["meta"] == "off":
        return f"כמות ×{scaling.factor_label(scale)}" if scale and scale != 1 else ""
    if scale and scale != 1:
        parts.append(f"כמות ×{scaling.factor_label(scale)}")
    if recipe.get("servings"):
        parts.append("מנות: " + scaling.scale_servings(str(recipe["servings"]), scale))
    if recipe.get("time_minutes"):
        parts.append("זמן הכנה: " + str(recipe["time_minutes"]))
    return " · ".join(parts)


def _page_html(recipe, section, items, ordered, start_number, pager, low_battery,
               meta="", columns=1, style=None):
    st = _style(style)
    return _env.get_template("recipe_page.html").render(
        columns=columns,
        title=recipe["title_he"],
        section=section,
        meta=meta,
        items=items,
        ordered=ordered and st["display"]["numbers"] == "on",
        start_number=start_number,
        pager=pager,
        low_battery=low_battery,
        font_regular=st["font"]["regular"],
        font_bold=st["font"]["bold"],
        font_variable=st["font"]["variable"],
        scale=st["scale"],
        line_height=st["line_height"],
    )


def _pack(page, recipe, section, items, ordered, low_battery, columns=1, style=None) -> list[list[str]]:
    """Split `items` into groups that each fit one 800x480 screen.

    Heights are measured in the real browser rather than estimated: step text
    varies enormously (one line to a full paragraph), so any line-count guess
    either wastes most of the screen or overflows it. Renders the whole list
    once, reads each <li>'s height, then fills pages greedily.
    """
    if not items:
        return []
    # Measure with the same column count the real page uses: a narrower column
    # wraps text differently, so heights measured single-column would be wrong.
    page.set_content(
        _page_html(recipe, section, items, ordered, 1, "", low_battery, columns=columns, style=style),
        wait_until="networkidle",
    )
    measured = page.evaluate(
        """() => {
            const box = document.querySelector('.content');
            const lis = [...document.querySelectorAll('.content li')];
            return {
                available: box.clientHeight,
                heights: lis.map(li => {
                    const s = window.getComputedStyle(li);
                    return li.offsetHeight + parseFloat(s.marginBottom || 0);
                }),
            };
        }"""
    )
    # Each column is a full screen-height of space. Trim a little off the budget
    # because the browser balances columns rather than filling them exactly.
    available = measured["available"] * columns * 0.96
    heights = measured["heights"]

    pages, current, used = [], [], 0.0
    for item, height in zip(items, heights):
        # An item taller than a whole screen can never fit; give it its own page
        # and let it clip rather than looping forever.
        if current and used + height > available:
            pages.append(current)
            current, used = [], 0.0
        current.append(item)
        used += height
    if current:
        pages.append(current)
    return pages


def _fits_on_one_page(page, recipe, low_battery, style=None, scale=1) -> bool:
    """True if the original two-column layout holds the whole recipe. Short
    recipes keep that denser look; only long ones get paginated, and every one
    when the screen settings say ingredients above the steps."""
    if _style(style)["display"]["layout"] == "stacked":
        return False
    page.set_content(_render_html(recipe, low_battery=low_battery, style=style, scale=scale),
                     wait_until="networkidle")
    return page.evaluate(
        "() => document.body.scrollHeight <= document.body.clientHeight"
        " && [...document.querySelectorAll('.col')].every("
        "     c => c.scrollHeight <= c.clientHeight)"
    )


def render_recipe_pages(recipe: dict, low_battery: bool = False, style: dict | None = None,
                        scale: int = 1) -> list[bytes]:
    """Render a recipe as one or more 800x480 screens.

    Returns plain (undithered) PNGs, one per page. A recipe that fits keeps the
    two-column layout as a single page; longer ones become single-column pages —
    ingredients first, then the steps — so nothing is silently cut off.
    """
    ingredients = scaling.scale_ingredients(_lines(recipe["ingredients_he"]), scale)
    steps = _lines(recipe["steps_he"])   # cooking times do not scale with quantity

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": PANEL_WIDTH, "height": PANEL_HEIGHT})
        try:
            if _fits_on_one_page(page, recipe, low_battery, style, scale):
                return [page.screenshot()]

            # Ingredients are short lines and pack well two-up; steps are
            # paragraphs and stay one column, where they are easier to read from
            # across a kitchen.
            ing_pages = _pack(page, recipe, "מצרכים", ingredients, False, low_battery, columns=2, style=style)
            step_pages = _pack(page, recipe, "הוראות הכנה", steps, True, low_battery, columns=1, style=style)
            total = len(ing_pages) + len(step_pages)

            shots, n, step_start = [], 0, 1
            for group in ing_pages:
                n += 1
                page.set_content(
                    _page_html(recipe, "מצרכים", group, False, 1,
                               f"{n}/{total}", low_battery,
                               meta=_meta_line(recipe, scale, style) if n == 1 else "",
                               columns=2, style=style),
                    wait_until="networkidle",
                )
                shots.append(page.screenshot())
            for group in step_pages:
                n += 1
                page.set_content(
                    _page_html(recipe, "הוראות הכנה", group, True, step_start,
                               f"{n}/{total}", low_battery, style=style),
                    wait_until="networkidle",
                )
                shots.append(page.screenshot())
                step_start += len(group)
            return shots
        finally:
            browser.close()


def render_recipe_device_pages(recipe: dict, low_battery: bool = False,
                               style: dict | None = None, scale: int = 1) -> list[bytes]:
    """Every page of a recipe, each as a device-ready dithered PNG."""
    return [_to_device_png(p)
            for p in render_recipe_pages(recipe, low_battery=low_battery, style=style, scale=scale)]


def render_recipe_device_png(recipe: dict, low_battery: bool = False) -> bytes:
    """Render a recipe to a dithered black/white PNG (stored 8-bit), ready for the device's
    ESPHome `online_image` (format: PNG, type: BINARY) to fetch and draw."""
    return _to_device_png(render_recipe_png(recipe, low_battery=low_battery))


def _to_device_png(png_bytes: bytes) -> bytes:
    img = Image.open(BytesIO(png_bytes)).convert("L")
    img = img.resize((PANEL_WIDTH, PANEL_HEIGHT))
    bitmap = img.convert("1", dither=Image.FLOYDSTEINBERG)
    out = BytesIO()
    # Dither to pure black/white (correct for a 1-bit e-ink panel), but write the
    # file as 8-bit greyscale rather than a 1-bit PNG. ESPHome decodes with pngle,
    # and 8-bit is the only depth actually proven to decode on this device; a
    # 1-bit source was never confirmed working. Pixel values are still only
    # 0 and 255, so `type: BINARY` thresholds them identically and the rendered
    # result is visually unchanged — this only widens the stored bit depth.
    bitmap.convert("L").save(out, format="PNG")
    return out.getvalue()


if __name__ == "__main__":
    # Quick manual test: render a sample Hebrew recipe to server/preview_test.png
    sample = {
        "title_he": "מרק עדשים כתומות",
        "servings": "4",
        "time_minutes": "35",
        "ingredients_he": "כוס עדשים כתומות\nבצל קצוץ\n2 גזרים קצוצים\n2 שיני שום\nכפית כמון\nמלח ופלפל לפי הטעם\nליטר מים או ציר ירקות",
        "steps_he": "מטגנים את הבצל והשום בסיר עם מעט שמן עד שקוף\nמוסיפים את הגזר והכמון ומטגנים 2 דקות נוספות\nמוסיפים את העדשים והמים ומביאים לרתיחה\nמבשלים על אש נמוכה כ-25 דקות עד שהעדשים רכות\nמתבלים במלח ופלפל וטוחנים חלקית אם רוצים מרק סמיך",
    }
    data = render_recipe_device_png(sample)
    out_path = BASE_DIR / "preview_test.png"
    out_path.write_bytes(data)
    print(f"wrote {out_path} ({len(data)} bytes)")
