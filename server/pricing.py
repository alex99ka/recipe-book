"""Ingredient prices and what a recipe costs.

A price belongs to one ingredient line: what the amount that line uses costs,
in shekels. It is saved with the text the line had when it was priced, because
the lines are not ours — Mealie owns them and the translation rewrites them —
and either can change after a price was entered.

A re-translation rewords lines but never adds or drops one (ai.py's prompt
insists on one line per source line), so while the number of lines is the same,
a line's position still says which ingredient it is: its price is kept, but
marked for a re-check since the wording, and maybe the amount, moved. Once a
Mealie edit adds or removes a line, positions mean nothing, and only lines whose
text is unchanged keep their price.
"""
import math
import re


def parse_price(text: str):
    """'12.5', '12,5', '₪12' -> a number of shekels; blank or junk -> None."""
    text = (text or "").replace("₪", "").replace(",", ".").strip()
    try:
        value = float(text)
    except ValueError:
        return None
    return value if math.isfinite(value) and value >= 0 else None


def match(lines: list[str], saved: list[dict]) -> list[dict]:
    """Pair each current line with its saved price.

    Returns {'line', 'price', 'was'} per line. 'was' is the old text when the
    price was kept by position although the line reads differently now.
    """
    by_text = {s["line"]: s["price"] for s in saved if s["price"] is not None}
    same_shape = len(lines) == len(saved)
    out = []
    for i, line in enumerate(lines):
        old = saved[i] if same_shape else None
        if old and old["line"] == line:
            out.append({"line": line, "price": old["price"], "was": None})
        elif line in by_text:
            out.append({"line": line, "price": by_text[line], "was": None})
        elif old and old["price"] is not None:
            out.append({"line": line, "price": old["price"], "was": old["line"]})
        else:
            out.append({"line": line, "price": None, "was": None})
    return out


# "4", "4-6" (the lower end, i.e. the dearer plate), "כ-2 מנות" or Mealie's raw
# "4.0". Only a count of portions qualifies: these recipes also say "תבנית 20X20",
# "קוטר 24/26", "כ-500 גרם" or "צנצנת של 500 מ\"ל" there, and the first number of
# those is a pan size or a weight, which would divide the cost by 20 or 500.
PORTIONS = re.compile(r"^\s*(?:כ-?\s*)?(\d+(?:\.\d+)?)(?:\s*-\s*\d+(?:\.\d+)?)?\s*(?:מנות|סועדים)?\s*$")


def portions(servings: str) -> float:
    """How many plates the recipe makes, or 0 when the text isn't a count of them."""
    m = PORTIONS.match(servings or "")
    return float(m.group(1)) if m else 0


def summary(matched: list[dict], servings: str):
    """Cost of the recipe as written, or None when nothing is priced yet, so a
    recipe nobody has priced shows no cost and no "missing" marks."""
    prices = [m["price"] for m in matched if m["price"] is not None]
    if not prices:
        return None
    total = sum(prices)
    n = portions(servings)
    return {
        "total": round(total, 2),
        "servings": n or None,
        "per_serving": round(total / n, 2) if n else None,
        "missing": sum(m["price"] is None for m in matched),
        "stale": sum(m["was"] is not None for m in matched),
    }
