"""The font choices offered for the e-ink display.

All of these carry a full Hebrew glyph set — most attractive Latin fonts do
not, and silently fall back to a system font for Hebrew text, which looks
broken on an RTL recipe card. Each entry names the files to load; where a
family ships a variable font, one file covers every weight and Chromium
interpolates, so `bold` can be None.
"""
from pathlib import Path

FONTS_DIR = Path(__file__).parent / "static" / "fonts"

# key -> (Hebrew label, regular file, bold file or None for variable fonts)
FONTS = {
    "noto":        ("נוטו סאנס — נקי וברור",      "NotoSansHebrew-Regular.ttf", "NotoSansHebrew-Bold.ttf"),
    "rubik":       ("רוביק — מודרני ועגול",        "Rubik.ttf",                  None),
    "heebo":       ("חיבו — גיאומטרי",             "Heebo.ttf",                  None),
    "assistant":   ("אסיסטנט — קריא במיוחד",       "Assistant.ttf",              None),
    "alef":        ("אלף — קלאסי",                 "Alef-Regular.ttf",           "Alef-Bold.ttf"),
    "varela":      ("ורלה ראונד — ידידותי",        "VarelaRound-Regular.ttf",    None),
    "frank":       ("פרנק-רוהל — ספרותי",          "FrankRuhlLibre.ttf",         None),
    "david":       ("דוד — מסורתי",                "DavidLibre-Regular.ttf",     "DavidLibre-Bold.ttf"),
    "miriam":      ("מרים — רזה ואלגנטי",          "MiriamLibre.ttf",            None),
    "secular":     ("סקולר — כותרות בולטות",       "SecularOne-Regular.ttf",     None),
}

DEFAULT_FONT = "noto"

# Multiplier applied to every font-size on the page. The panel is read from
# across a kitchen, and what is comfortable varies by eyesight and by whether
# you are wearing glasses with flour on your hands.
SCALES = {
    "90":  "קטן",
    "100": "רגיל",
    "115": "גדול",
    "130": "גדול מאוד",
    "150": "ענק",
}

DEFAULT_SCALE = "100"


def resolve(key: str) -> dict:
    """File URLs and metadata for a font key, falling back to the default."""
    label, regular, bold = FONTS.get(key) or FONTS[DEFAULT_FONT]
    reg_path = FONTS_DIR / regular
    bold_path = FONTS_DIR / bold if bold else reg_path
    return {
        "key": key if key in FONTS else DEFAULT_FONT,
        "label": label,
        "regular": reg_path.as_posix(),
        "bold": bold_path.as_posix(),
        # A variable font covers all weights in one file; telling the template
        # lets it avoid declaring a second @font-face that would just duplicate
        # the same file and confuse weight selection.
        "variable": bold is None,
    }


def scale_factor(value: str) -> float:
    try:
        pct = int(value)
    except (TypeError, ValueError):
        pct = int(DEFAULT_SCALE)
    return max(70, min(200, pct)) / 100.0
