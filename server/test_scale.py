"""Check the ingredient scaler against the quantity formats these recipes use.

Worth having as a file rather than a one-off: the parser has to cope with plain
integers, fractions, mixed numbers, PDF superscript fractions, decimals, ranges
and lines carrying two separate amounts — and a silent mistake here changes what
someone puts in a pot.
"""
from playwright.sync_api import sync_playwright

CASES = [
    ("2 קילו אסאדו", "4 קילו אסאדו"),
    ("1/2 כפית סודה", "1 כפית סודה"),
    ("¹/₂ כוס קמח", "1 כוס קמח"),
    ("240 מל רוטב", "480 מל רוטב"),
    ("1 1/2 כפיות טימין", "3 כפיות טימין"),
    ("2-3 שיני שום", "4-6 שיני שום"),
    ("1/4 כוס (60 מל) מים", "1/2 כוס (120 מל) מים"),
    ("0.5 ליטר חלב", "1 ליטר חלב"),
    ("3/4 כוס סוכר", "1 1/2 כוס סוכר"),
    # No number to multiply: marked rather than silently left wrong.
    ("כף מלח גס", "×2 כף מלח גס"),
]


def main():
    lis = "".join(f"<li>{src}</li>" for src, _ in CASES)
    html = (
        "<ul class='ing' id='ingList'>" + lis + "</ul>"
        "<div class='scalebar'><button class='scalebtn' data-factor='2'>x2</button></div>"
        "<input id='scaleCustom' type='number' value='1'>"
        "<div id='scaleBadge' hidden></div>"
    )
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        pg.goto("http://localhost:8000/")   # same origin, so the script loads
        pg.set_content(html)
        pg.add_script_tag(url="/static/js/scale.js")
        # set_content fires DOMContentLoaded before the script attaches, so nudge it
        pg.evaluate("() => document.dispatchEvent(new Event('DOMContentLoaded'))")
        pg.click(".scalebtn")
        got = pg.evaluate(
            "() => [...document.querySelectorAll('#ingList li')].map(l => l.textContent.trim())")
        b.close()

    ok = 0
    for (src, want), have in zip(CASES, got):
        mark = "ok  " if have == want else "FAIL"
        if have == want:
            ok += 1
        else:
            print(f"  {mark} {src}")
            print(f"        want: {want}")
            print(f"        got : {have}")
    print(f"\n{ok}/{len(CASES)} passed")
    return 0 if ok == len(CASES) else 1


if __name__ == "__main__":
    raise SystemExit(main())
