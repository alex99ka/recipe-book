"""Scale ingredient lines written as free text, for the screen's render.

The same parser as the app's lib/recipes/scaling.dart: a line is read as text
and amounts (a value, a range's top, and the unit or counted thing after it);
scaling multiplies the values and writes each unit in the form its new number
needs (כף → 2 כפות, стакан → 2 стакана, cup → 2 cups). test_scale.py and the
app's test/scaling_test.dart share one table of cases, so the screen and the
app never disagree on an amount. Change one, change both.

static/js/scale.js (the old web recipe page) still has the earlier,
numbers-only rules. shortcut: that page had no visits in the last 30 days of
logs; port it, or delete the page, if anyone opens it again.
"""
import math
import re
from dataclasses import dataclass, replace
from typing import Optional

_SUP = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")
_SUB = str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")
_VULGAR = {
    "½": "1/2", "⅓": "1/3", "⅔": "2/3", "¼": "1/4", "¾": "3/4", "⅕": "1/5",
    "⅖": "2/5", "⅗": "3/5", "⅘": "4/5", "⅙": "1/6", "⅚": "5/6", "⅛": "1/8",
    "⅜": "3/8", "⅝": "5/8", "⅞": "7/8",
}

# Mixed numbers first, then fractions, then plain numbers — order matters, or
# "1 1/2" matches as "1" followed by "1/2".
_NUM = re.compile(r"(\d+)\s+(\d+)/(\d+)|(\d+)/(\d+)|(\d+(?:[.,]\d+)?)")

# Denominators a cook actually measures with.
_NICE = [(1, 2), (1, 3), (2, 3), (1, 4), (3, 4), (1, 8), (3, 8), (5, 8),
         (7, 8), (1, 6), (5, 6)]


def normalise(text: str) -> str:
    """Plain digits and a/b fractions, whatever form the source used."""
    text = (text or "").translate(_SUP).translate(_SUB)
    for ch, rep in _VULGAR.items():
        text = text.replace(ch, rep)
    return text


def pretty(value: float) -> str:
    """Render a number the way a recipe would: 3/4, not 0.75."""
    rounded = round(value, 3)
    if abs(rounded - round(rounded)) < 0.001:
        return str(int(round(rounded)))

    whole = int(rounded // 1)
    frac = rounded - whole
    best, best_err = None, 0.045
    for n, d in _NICE:
        err = abs(frac - n / d)
        if err < best_err:
            best, best_err = (n, d), err
    if best:
        f = f"{best[0]}/{best[1]}"
        return f"{whole} {f}" if whole else f
    r = round(rounded, 2)
    return str(int(r)) if r == int(r) else str(r)


# ---- the words a number changes ----

@dataclass(frozen=True)
class Noun:
    """A unit or a counted thing. forms: one / many (he, en), or one / few /
    many (ru); a single form never changes (גרם, ml, ст. л.). alone: written
    alone it means one ("כף חרדל")."""
    lang: str
    forms: tuple
    alone: bool = False

    def form_for(self, v: float) -> str:
        if len(self.forms) == 1:
            return self.forms[0]
        if self.lang != "ru":
            return self.forms[0] if v <= 1 else self.forms[1]
        if v != round(v):
            return self.forms[1]  # 0,5 стакана, 1,5 стакана
        n = int(round(v)) % 100
        if n % 10 == 1 and n != 11:
            return self.forms[0]
        if 2 <= n % 10 <= 4 and not 12 <= n <= 14:
            return self.forms[1]
        return self.forms[2]


def _n(lang, *forms, alone=False):
    return Noun(lang, tuple(forms), alone)


# Keep in step with `nouns` in the app's scaling.dart.
NOUNS = [
    # Hebrew units: alone they mean one
    _n("he", "כף", "כפות", alone=True), _n("he", "כפית", "כפיות", alone=True),
    _n("he", "כוס", "כוסות", alone=True), _n("he", "קורט", "קורטים", alone=True),
    _n("he", "שקית", "שקיות", alone=True), _n("he", "שקיק", "שקיקים", alone=True),
    _n("he", "חבילה", "חבילות", alone=True), _n("he", "קופסה", "קופסאות", alone=True),
    _n("he", "קופסא", "קופסאות", alone=True), _n("he", "פחית", "פחיות", alone=True),
    _n("he", "צנצנת", "צנצנות", alone=True), _n("he", "גביע", "גביעים", alone=True),
    _n("he", "צרור", "צרורות", alone=True), _n("he", "ענף", "ענפים", alone=True),
    _n("he", "חופן", "חופנים", alone=True),
    _n("he", "פרוסה", "פרוסות"),  # alone it is "sliced": "– פרוסה דק"
    _n("he", "פרוסת", "פרוסות", alone=True),  # פרוסת לחם
    _n("he", "מקל", "מקלות", alone=True),
    _n("he", "שן", "שיני", alone=True),  # שן שום → 2 שיני שום
    _n("he", "ראש", "ראשי", alone=True),
    # construct forms: "קופסת חלב", "חתיכת ג'ינג'ר"
    _n("he", "קופסת", "קופסאות", alone=True), _n("he", "חבילת", "חבילות", alone=True),
    _n("he", "חתיכת", "חתיכות", alone=True), _n("he", "כוסית", "כוסיות", alone=True),
    _n("he", "קמצוץ", "קמצוצים", alone=True),
    _n("he", "ליטר", alone=True), _n("he", "קילו", alone=True),
    _n("he", "גרם"), _n("he", "גר'"), _n("he", "גר׳"), _n("he", "מל"),
    _n("he", 'מ"ל'), _n("he", "מ״ל"), _n("he", 'ק"ג'), _n("he", "ק״ג"),  # both quote marks
    # Hebrew things counted by number
    _n("he", "ביצה", "ביצים"), _n("he", "בצל", "בצלים"), _n("he", "גזר", "גזרים"),
    _n("he", "עגבנייה", "עגבניות"), _n("he", "עגבניה", "עגבניות"),
    _n("he", "מלפפון", "מלפפונים"), _n("he", "לימון", "לימונים"),
    _n("he", "תפוח אדמה", "תפוחי אדמה"), _n("he", "תפוח", "תפוחים"),
    _n("he", "קישוא", "קישואים"), _n("he", "חציל", "חצילים"), _n("he", "פלפל", "פלפלים"),
    _n("he", "בטטה", "בטטות"), _n("he", "בננה", "בננות"), _n("he", "תפוז", "תפוזים"),
    _n("he", "חתיכה", "חתיכות"),
    _n("he", "עלה", "עלי"),  # עלה דפנה → 2 עלי דפנה
    # English
    _n("en", "cup", "cups"), _n("en", "tablespoon", "tablespoons"), _n("en", "teaspoon", "teaspoons"),
    _n("en", "pinch", "pinches"), _n("en", "clove", "cloves"), _n("en", "can", "cans"),
    _n("en", "tin", "tins"), _n("en", "pack", "packs"), _n("en", "packet", "packets"),
    _n("en", "bunch", "bunches"), _n("en", "sprig", "sprigs"), _n("en", "slice", "slices"),
    _n("en", "stick", "sticks"), _n("en", "handful", "handfuls"), _n("en", "head", "heads"),
    _n("en", "piece", "pieces"), _n("en", "jar", "jars"), _n("en", "bag", "bags"),
    _n("en", "egg", "eggs"), _n("en", "onion", "onions"), _n("en", "carrot", "carrots"),
    _n("en", "potato", "potatoes"), _n("en", "tomato", "tomatoes"), _n("en", "lemon", "lemons"),
    _n("en", "banana", "bananas"), _n("en", "apple", "apples"),
    _n("en", "tbsp"), _n("en", "tbs"), _n("en", "tsp"), _n("en", "g"), _n("en", "kg"),
    _n("en", "ml"), _n("en", "l"), _n("en", "oz"), _n("en", "lb"), _n("en", "lbs"),
    # Russian
    _n("ru", "стакан", "стакана", "стаканов"), _n("ru", "ложка", "ложки", "ложек"),
    _n("ru", "щепотка", "щепотки", "щепоток"), _n("ru", "пакет", "пакета", "пакетов"),
    _n("ru", "пакетик", "пакетика", "пакетиков"), _n("ru", "банка", "банки", "банок"),
    _n("ru", "пачка", "пачки", "пачек"), _n("ru", "зубчик", "зубчика", "зубчиков"),
    _n("ru", "головка", "головки", "головок"), _n("ru", "штука", "штуки", "штук"),
    _n("ru", "яйцо", "яйца", "яиц"), _n("ru", "луковица", "луковицы", "луковиц"),
    _n("ru", "морковь", "моркови", "морковей"), _n("ru", "картофелина", "картофелины", "картофелин"),
    _n("ru", "помидор", "помидора", "помидоров"), _n("ru", "лимон", "лимона", "лимонов"),
    _n("ru", "ст. л."), _n("ru", "ст.л."), _n("ru", "ч. л."), _n("ru", "ч.л."),
    _n("ru", "г"), _n("ru", "гр"), _n("ru", "кг"), _n("ru", "мл"), _n("ru", "л"),
]

# Each written form → its noun, and whether it is the "one" form. Later
# entries win, as in the app's map.
_FORM_OF = {}
for _noun in NOUNS:
    for _i, _f in enumerate(_noun.forms):
        _FORM_OF[_f] = (_noun, _i == 0)

# Hebrew adjectives after a unit that turns plural: כוס חד-פעמית → 2 כוסות חד-פעמיות.
_HE_PLURAL = {
    "חד-פעמית": "חד-פעמיות", "חד פעמית": "חד פעמיות", "גדושה": "גדושות", "שטוחה": "שטוחות", "מלאה": "מלאות",
    "גדולה": "גדולות", "קטנה": "קטנות", "בינונית": "בינוניות", "אדומה": "אדומות", "ירוקה": "ירוקות",
    "בשלה": "בשלות", "טרייה": "טריות", "גדול": "גדולים", "קטן": "קטנים", "בינוני": "בינוניים",
    "אדום": "אדומים", "צהוב": "צהובים", "ירוק": "ירוקים", "טרי": "טריים", "בשל": "בשלים", "מלא": "מלאים",
    "סגול": "סגולים", "לבן": "לבנים", "ארוך": "ארוכים", "קצוץ": "קצוצים", "קצוצה": "קצוצות", "פרוס": "פרוסים",
    "חתוך": "חתוכים", "חתוכה": "חתוכות", "מגורד": "מגורדים", "מגוררת": "מגוררות", "קלוף": "קלופים",
    "קלופה": "קלופות", "כתוש": "כתושים", "כתושה": "כתושות", "מבושל": "מבושלים", "מבושלת": "מבושלות",
    "שלם": "שלמים", "שלמה": "שלמות",
}

# Word amounts. Hebrew ones keep a joined ו, מ or כ: "וחצי שקית", "מחצי לימון", "כחצי כוס".
_HE_WORDS = {
    "שלושת רבעי": 0.75, "שני שלישי": 2 / 3, "חצי": 0.5, "רבע": 0.25, "שליש": 1 / 3,
    "שתי": 2.0, "שני": 2.0, "שתיים": 2.0, "שלוש": 3.0, "שלושה": 3.0, "ארבע": 4.0, "ארבעה": 4.0,
    "חמש": 5.0, "חמישה": 5.0,
}
_EN_WORDS = {"half a": 0.5, "half an": 0.5, "a": 1.0, "an": 1.0, "one": 1.0, "two": 2.0, "three": 3.0}

_L = "א-תa-zA-Zа-яёА-ЯЁ"


def _alt(words):
    return "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True))


_NUMPAT = r"\d+\s+\d+/\d+|\d+/\d+|\d+(?:[.,]\d+)?"
_RU_FEW = [n.forms[1] for n in NOUNS if n.lang == "ru" and len(n.forms) == 3]
_TOKEN = re.compile(
    rf"(?P<num>(?:{_NUMPAT})(?:\s*[-–]\s*(?:{_NUMPAT}))?)"
    rf"|(?<![{_L}])(?P<pre>[ומכ]?)(?P<he>{_alt(_HE_WORDS)})(?![{_L}])"
    rf"|(?<![{_L}])(?P<en>{_alt(_EN_WORDS)})(?![{_L}])"
    # полпакета, пол-стакана: half, joined to the unit's "few" form
    rf"|(?<![{_L}])пол-?(?P<pol>{_alt(_RU_FEW)})(?![{_L}])"
    rf"|(?<![{_L}])(?P<noun>{_alt(_FORM_OF)})(?![{_L}])",
    re.IGNORECASE,
)

# Between a number and its unit: spaces, and in English an adjective ("2 large eggs").
_GAP = re.compile(r"^\s+(?:(large|small|medium|big|ripe|fresh|whole|heaped|heaping|level)\s+)?$")
# A Russian adjective between number and unit: "1 одноразовый стакан".
_RU_ADJ = re.compile(r"^\s+([а-яё]+(?:ый|ий|ой|ая|яя|ое|ее))\s+$")
# Numbers that are never amounts: 180 degrees, 1%.
_NOT_AMOUNT = re.compile(r"^\s*(?:מעלות|°|%|degrees?)", re.IGNORECASE)
# Centimetres are a size after a size word ("תבנית 26 ס"מ"), an amount otherwise ("10 ס"מ בצל ירוק").
_CM = re.compile(r'^\s*(?:ס["״]מ|סמ|מ["״]מ|cm|mm|см|мм)', re.IGNORECASE)
_SIZE_WORD = re.compile(r"תבנית|בגודל|קוטר|בעובי|באורך|pan|tin|dish|diameter|thick|форм|диаметр", re.IGNORECASE)
# Lines with no amount that stay as they are at any size: salt, oil for frying.
_TO_TASTE = re.compile(
    r"לפי הטעם|לפי הצורך|לפי הרצון|מלח|לטיגון|לקישוט|קישוט|לעיטור|להברשה|להגשה|למריחה|לשימון|מעט|קצת|"
    r"to taste|for frying|for serving|to garnish|for garnish|a little|"
    r"for greasing|salt|по вкусу|для жарки|для подачи|соль|%",
    re.IGNORECASE,
)
_SECTION = re.compile(r"^[^:\d]{1,30}:\s*")  # "לבלילה: "
_HE_ADJECTIVE = re.compile(rf"^(\s+)({_alt(_HE_PLURAL)})(?![{_L}])")
_ONE = re.compile(r"^\s+(?:אחד|אחת)(?![א-ת])")  # "תפוח אחד"
_PER = re.compile(r"(?:לכל|per|each|на каждый|на)\s+$", re.IGNORECASE)  # "לכל ליטר מים": a rate
_AND_HALF = re.compile(r"^\s+וחצי(?![א-ת])")  # "כוס וחצי": the half belongs to the amount before it
_DASH = re.compile(r"\s*[-–]\s*")


# ---- spoons and cups ----
# Scaled amounts in these units are written in measures a kitchen has, so half
# a tablespoon is 1 1/2 teaspoons, not "1/2 tbsp". Counted in teaspoons:
# 1 cup = 16 tbsp = 48 tsp (240 ml, the Israeli and the US cup). A стакан is
# 200 or 250 ml, so Russian converts its spoons only.
_TSP = {"cup": 48, "tbsp": 3, "tsp": 1}
_VOLUME = {"כוס": "cup", "כף": "tbsp", "כפית": "tsp", "cup": "cup", "tablespoon": "tbsp",
           "tbsp": "tbsp", "tbs": "tbsp", "teaspoon": "tsp", "tsp": "tsp",
           "ст. л.": "tbsp", "ст.л.": "tbsp", "ч. л.": "tsp", "ч.л.": "tsp"}
_WRITE = {  # (language, abbreviated) -> how each measure is written
    ("he", False): {"cup": "כוס", "tbsp": "כף", "tsp": "כפית", "pinch": "קורט"},
    ("en", False): {"cup": "cup", "tbsp": "tablespoon", "tsp": "teaspoon", "pinch": "a pinch"},
    ("en", True): {"cup": "cup", "tbsp": "tbsp", "tsp": "tsp", "pinch": "a pinch"},
    ("ru", False): {"tbsp": "ст. л.", "tsp": "ч. л.", "pinch": "щепотка"},
    ("ru", True): {"tbsp": "ст.л.", "tsp": "ч.л.", "pinch": "щепотка"},
}
_AND = {"he": " ו-", "en": " + ", "ru": " + "}
_CUPS = (0, 1 / 4, 1 / 3, 1 / 2, 2 / 3, 3 / 4)  # the cups in a measuring set
_EPS = 0.01


def _on(v: float, fracs) -> bool:
    """v is a whole number plus one of fracs."""
    return any(abs(v - round(v - f) - f) < _EPS for f in fracs)


def _spoons(tsp: float) -> list:
    """Whole tablespoons, then teaspoons."""
    tb = math.floor(tsp / 3 + _EPS)
    tsp -= tb * 3
    if tb and abs(tsp - 1.5) < _EPS:
        tb, tsp = tb + 0.5, 0  # 1 1/2 tbsp, not 1 tbsp + 1 1/2 tsp
    return ([("tbsp", tb)] if tb else []) + ([("tsp", tsp)] if tsp >= 1 / 8 - _EPS else [])


def measures(tsp: float, cups: bool = True) -> list:
    """tsp teaspoons as [(measure, count)], largest first: one measure when it
    comes out even (1/2 cup, 1 1/2 tbsp, 3/4 tsp), else cups, then whole
    tablespoons, then teaspoons. Under 1/8 teaspoon is a pinch."""
    if tsp < 1 / 8 - _EPS:
        return [("pinch", 0)]
    if cups and tsp >= 12 - _EPS and _on(tsp / 48, _CUPS):
        return [("cup", tsp / 48)]
    tb = tsp / 3
    if tsp >= 3 - _EPS and _on(tb, (0, 1 / 2)) and (tb <= 4 + _EPS or not cups):
        return [("tbsp", tb)]  # past 4 tbsp a cup measure is fewer scoops
    if tsp < 3 - _EPS:
        return [("tsp", tsp)]
    if not cups or tsp < 12 - _EPS:
        return _spoons(tsp)
    # A cup measure and spoons for the rest (under 1/4 cup): the fewest
    # parts, whole tablespoons over teaspoons, so 3/8 cup is 1/4 cup + 2 tbsp.
    n = math.floor(tsp / 48 + _EPS)
    options = []
    for c in {w + f for w in (n - 1, n) for f in _CUPS if w + f > 0}:
        if 0 <= tsp - c * 48 + _EPS < 12:
            parts = [("cup", c)] + _spoons(tsp - c * 48)
            options.append(((len(parts), any(k == "tsp" for k, _ in parts), -c), parts))
    return min(options)[1]


def factor_label(factor: float) -> str:
    return "½" if factor == 0.5 else pretty(factor)


def _parse(s: str) -> float:
    s = s.strip()
    m = re.fullmatch(r"(\d+)\s+(\d+)/(\d+)", s)
    if m:
        return int(m[1]) + int(m[2]) / int(m[3])
    m = re.fullmatch(r"(\d+)/(\d+)", s)
    if m:
        return int(m[1]) / int(m[2])
    return float(s.replace(",", "."))


def _ru_plural(adj: str) -> str:
    stem = adj[:-2]
    soft = re.search(r"(ий|яя|ее)$", adj) or re.search(r"[кгхжшщч]$", stem)
    return stem + ("их" if soft else "ых")


@dataclass(frozen=True)
class Amount:
    """One amount in a line: its value (and a range's top), and what it counts."""
    value: float
    up_to: Optional[float] = None
    dash: str = "-"            # as the recipe wrote the range
    noun: Optional[Noun] = None
    was_one: bool = False      # the noun was written in its "one" form
    word: Optional[str] = None  # written as a word ("חצי", "a"); "" when not written ("כף חרדל")
    prefix: str = ""           # a joined Hebrew ו / מ / כ
    adjective: Optional[str] = None  # one before the noun: "2 large eggs", "1 одноразовый стакан"

    def plus_half(self):
        return replace(self, value=self.value + 0.5, was_one=False, word=None)

    def turns(self, factor: float) -> bool:
        top = self.up_to if self.up_to is not None else self.value
        return self.was_one and self.noun.form_for(top * factor) != self.noun.forms[0]

    def measured(self, factor: float):
        """The spoons and cups to write instead of this unit, or None to keep it."""
        kind = (self.noun and self.up_to is None and self.adjective is None
                and _VOLUME.get(self.noun.forms[0]))
        if not kind:
            return None
        out = measures(self.value * factor * _TSP[kind], self.noun.lang != "ru")
        return None if len(out) == 1 and out[0][0] == kind else out

    def render(self, factor: float, convert: bool = True) -> str:
        out = self.measured(factor) if convert else None
        if out:
            lang, form = self.noun.lang, self.noun.forms[0]
            short = lang == "en" and form in ("tbsp", "tbs", "tsp") or lang == "ru" and " " not in form
            write = _WRITE[(lang, short)]
            words = [write["pinch"] if k == "pinch" else f"{pretty(n)} {_FORM_OF[write[k]][0].form_for(n)}"
                     for k, n in out]
            return (f"{self.prefix}-" if self.prefix else "") + _AND[lang].join(words)
        v = self.value * factor
        top = None if self.up_to is None else self.up_to * factor
        form = self.noun.form_for(top if top is not None else v) if self.noun else None
        if self.word is not None and self.noun and self.noun.lang == "he" and v == 1:
            return self.prefix + form  # ×2 of "חצי שקית" is "שקית"
        number = pretty(v) if top is None else f"{pretty(v)}{self.dash}{pretty(top)}"
        joined = f"{self.prefix}-" if self.prefix else ""  # ו-2 כוסות
        if form is None:
            return joined + number
        adj = ""
        if self.adjective is not None:
            plural = self.noun.lang == "ru" and self.turns(factor)
            adj = (_ru_plural(self.adjective) if plural else self.adjective) + " "
        return f"{joined}{number} {adj}{form}"


@dataclass(frozen=True)
class ParsedIngredient:
    """A line as text and Amounts, in order."""
    source: str
    parts: tuple

    @property
    def amounts(self):
        return [p for p in self.parts if isinstance(p, Amount)]

    def scaled(self, factor: float) -> str:
        if factor == 1:
            return self.source
        if not self.amounts:
            if _TO_TASTE.search(self.source) or self.source.rstrip().endswith(":"):
                return self.source  # "לציר:" is a heading
            # nothing to multiply: a visible ×N beats being silently wrong
            m = _SECTION.match(self.source)
            head = m[0] if m else ""
            return f"{head}×{factor_label(factor)} {self.source[len(head):]}"
        out, before = [], None
        for i, p in enumerate(self.parts):
            if isinstance(p, Amount):
                after = self.parts[i + 1] if i + 1 < len(self.parts) else None
                # "כוס חד-פעמית", "כף גדושה": that cup or spoon, not a measure to convert
                fixed = isinstance(after, str) and bool(_HE_ADJECTIVE.match(after))
                out.append(p.render(float(factor), convert=not fixed))
            else:
                text = p
                m = _HE_ADJECTIVE.match(text)
                if (m and isinstance(before, Amount) and before.noun and before.noun.lang == "he"
                        and before.turns(float(factor))):
                    text = m[1] + _HE_PLURAL[m[2]] + text[m.end():]
                out.append(text)
            before = p
        return "".join(out)


def parse_ingredient(text: str) -> ParsedIngredient:
    clean = normalise(text)

    def not_amount(m):
        after = clean[m.end():]
        return bool(_NOT_AMOUNT.match(after) or (_CM.match(after) and _SIZE_WORD.search(clean[:m.start()])))

    tokens = list(_TOKEN.finditer(clean))
    parts = []
    at = 0

    def add(start, end, a):
        nonlocal at
        if start > at:
            parts.append(clean[at:start])
        half = _AND_HALF.match(clean[end:])
        parts.append(a.plus_half() if half else a)
        at = end + (len(half[0]) if half else 0)

    def form_of(word):
        return _FORM_OF.get(word) or _FORM_OF[word.lower()]  # matching ignores case ("Cup")

    # "כפית מלח גדושה 1", "כוס קשיו 1/4": a number with no unit after it is the
    # amount of a unit before it, so no unit on this line is "one" by itself.
    lone_number = False
    for i, m in enumerate(tokens):
        nxt = tokens[i + 1] if i + 1 < len(tokens) else None
        if m["num"] is None or not_amount(m):
            continue
        between = clean[m.end():nxt.start()] if nxt else ""
        if nxt is None or nxt["noun"] is None or not (_GAP.match(between) or _RU_ADJ.match(between)):
            lone_number = True

    i = 0
    while i < len(tokens):
        m = tokens[i]
        i += 1
        if m.start() < at:
            continue
        nxt = tokens[i] if i < len(tokens) else None
        noun = form_of(nxt["noun"]) if nxt is not None and nxt["noun"] is not None else None
        between = clean[m.end():nxt.start()] if nxt else ""
        gap = _GAP.match(between) if noun else None
        paired = noun is not None and gap is not None
        ru_adj = _RU_ADJ.match(between) if noun and noun[0].lang == "ru" else None

        if m["num"] is not None:
            if not_amount(m):
                continue  # a size, left as written
            num = m["num"]
            dash = _DASH.search(num)
            value = _parse(num[:dash.start()] if dash else num)
            top = _parse(num[dash.end():]) if dash else None
            d = dash[0] if dash else "-"
            if paired or ru_adj:
                adj = ru_adj[1] if ru_adj else gap[1]
                add(m.start(), nxt.end(), Amount(value, top, d, noun[0], noun[1], adjective=adj))
                i += 1
            else:
                add(m.start(), m.end(), Amount(value, top, d))
        elif (m["he"] or m["en"]) and paired and bool(m["he"]) == (noun[0].lang == "he"):
            value = _HE_WORDS[m["he"]] if m["he"] else _EN_WORDS[m["en"].lower()]
            add(m.start(), nxt.end(), Amount(value, noun=noun[0], was_one=noun[1],
                                             word=m["he"] or m["en"], prefix=m["pre"] or ""))
            i += 1
        elif m["pol"]:
            add(m.start(), m.end(), Amount(0.5, noun=form_of(m["pol"])[0], word="пол"))
        elif m["noun"] and _ONE.match(clean[m.end():]):
            add(m.start(), m.end(), Amount(1, noun=form_of(m["noun"])[0], was_one=True, word=""))  # "תפוח אחד"
            at += len(_ONE.match(clean[m.end():])[0])
        elif (m["noun"] and not lone_number and not _PER.search(clean[:m.start()])
              and form_of(m["noun"])[0].alone and form_of(m["noun"])[1]):
            add(m.start(), m.end(), Amount(1, noun=form_of(m["noun"])[0], was_one=True, word=""))  # "כף חרדל"
    if at < len(clean):
        parts.append(clean[at:])
    return ParsedIngredient(text, tuple(parts))


def scale_ingredients(lines, factor: float):
    """Each line with its amounts multiplied by factor; units follow their new number."""
    if not factor or factor == 1:
        return list(lines)
    return [parse_ingredient(line).scaled(factor) for line in lines]


def has_number(text: str) -> bool:
    return bool(_NUM.search(normalise(text)))


def scale_line(text: str, factor: float) -> str:
    """Multiply every number in a line, leaving the words where they are (servings)."""
    def repl(m):
        if m.group(1) is not None:
            value = int(m.group(1)) + int(m.group(2)) / int(m.group(3))
        elif m.group(4) is not None:
            value = int(m.group(4)) / int(m.group(5))
        else:
            value = float(m.group(6).replace(",", "."))
        return pretty(value * factor)

    return _NUM.sub(repl, normalise(text))


def scale_servings(servings: str, factor: float) -> str:
    """Multiply a serving count if it is numeric, else annotate it."""
    if not servings or not factor or factor == 1:
        return servings
    if has_number(servings):
        return scale_line(servings, factor)
    return f"{servings} ×{factor_label(factor)}"
