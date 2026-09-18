"""Scale ingredient quantities written as free text.

A deliberate port of static/js/scale.js. The browser copy gives instant feedback
while you tap ×2 in the app; this one is needed because the e-ink render happens
server-side. Two implementations of the same rules will drift unless something
holds them together, so test_scale.py runs both against one shared table of
cases — change the rules here and the JS test fails, and vice versa.
"""
import re
from fractions import Fraction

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
    return str(round(rounded, 2))


def has_number(text: str) -> bool:
    return bool(_NUM.search(normalise(text)))


def scale_line(text: str, factor: float) -> str:
    """Multiply every quantity in a line, leaving the words where they are."""
    def repl(m):
        if m.group(1) is not None:
            value = int(m.group(1)) + int(m.group(2)) / int(m.group(3))
        elif m.group(4) is not None:
            value = int(m.group(4)) / int(m.group(5))
        else:
            value = float(m.group(6).replace(",", "."))
        return pretty(value * factor)

    return _NUM.sub(repl, normalise(text))


def scale_ingredients(lines, factor: int):
    """Scale a list of ingredient lines.

    A line with no number ("כף מלח") cannot be multiplied — pluralising Hebrew
    units is a different problem — so it is prefixed with a visible ×N. Being
    obviously approximate beats being invisibly wrong about what goes in a pot.
    """
    if not factor or factor == 1:
        return list(lines)
    out = []
    for line in lines:
        if has_number(line):
            out.append(scale_line(line, factor))
        else:
            out.append(f"×{factor} {line}")
    return out


def scale_servings(servings: str, factor: int) -> str:
    """Multiply a serving count if it is numeric, else annotate it."""
    if not servings or not factor or factor == 1:
        return servings
    if has_number(servings):
        return scale_line(servings, factor)
    return f"{servings} ×{factor}"
