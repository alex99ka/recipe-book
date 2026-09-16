"""Renders a recipe (Hebrew, RTL) to an 800x480 1-bit bitmap for the e-ink panel.

Uses a real browser engine (Playwright/Chromium) so Hebrew RTL text layout is
handled correctly, instead of hand-rolling bitmap fonts on the device.
"""
from io import BytesIO
from pathlib import Path

from jinja2 import Environment, FileSystemLoader
from PIL import Image
from playwright.sync_api import sync_playwright

BASE_DIR = Path(__file__).parent
TEMPLATES_DIR = BASE_DIR / "templates"
FONTS_DIR = BASE_DIR / "static" / "fonts"

PANEL_WIDTH = 800
PANEL_HEIGHT = 480

_env = Environment(loader=FileSystemLoader(TEMPLATES_DIR))


def _render_html(recipe: dict, low_battery: bool = False) -> str:
    """Renders the Hebrew version of the recipe — this is what the e-ink device shows."""
    template = _env.get_template("recipe_render.html")
    return template.render(
        title=recipe["title_he"],
        servings=recipe["servings"],
        time_minutes=recipe["time_minutes"],
        ingredients=[line for line in recipe["ingredients_he"].splitlines() if line.strip()],
        steps=[line for line in recipe["steps_he"].splitlines() if line.strip()],
        low_battery=low_battery,
        font_regular=(FONTS_DIR / "NotoSansHebrew-Regular.ttf").as_posix(),
        font_bold=(FONTS_DIR / "NotoSansHebrew-Bold.ttf").as_posix(),
    )


def render_recipe_png(recipe: dict, low_battery: bool = False) -> bytes:
    """Render a recipe to a plain (grayscale, not yet dithered) PNG — used for browser preview."""
    html = _render_html(recipe, low_battery=low_battery)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": PANEL_WIDTH, "height": PANEL_HEIGHT})
        page.set_content(html, wait_until="networkidle")
        png_bytes = page.screenshot()
        browser.close()
    return png_bytes


def render_recipe_device_png(recipe: dict, low_battery: bool = False) -> bytes:
    """Render a recipe to a dithered black/white PNG (stored 8-bit), ready for the device's
    ESPHome `online_image` (format: PNG, type: BINARY) to fetch and draw."""
    png_bytes = render_recipe_png(recipe, low_battery=low_battery)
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
