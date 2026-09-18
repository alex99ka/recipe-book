"""Check both ingredient scalers against one shared table of cases.

The rules exist twice — static/js/scale.js for instant feedback in the app, and
scaling.py because the e-ink render happens server-side. Two copies drift unless
something holds them together, so both are tested here against the same
expectations: change one and this fails until the other follows.

The cases are the quantity formats these recipes actually use. A silent error
changes what someone puts in a pot.

    docker exec recipe-server python test_scale.py
"""
from playwright.sync_api import sync_playwright

import scaling

# (input, expected at x2)
CASES = [
    ("2 קילו אסאדו", "4 קילו אסאדו"),
    ("1/2 כפית סודה", "1 כפית סודה"),
    ("¹/₂ כוס קמח", "1 כוס קמח"),                      # superscript, from PDFs
    ("½ כוס חלב", "1 כוס חלב"),                        # vulgar fraction
    ("240 מל רוטב", "480 מל רוטב"),
    ("1 1/2 כפיות טימין", "3 כפיות טימין"),             # mixed number
    ("2-3 שיני שום", "4-6 שיני שום"),                   # range: both ends scale
    ("1/4 כוס (60 מל) מים", "1/2 כוס (120 מל) מים"),    # two amounts on one line
    ("0.5 ליטר חלב", "1 ליטר חלב"),
    ("3/4 כוס סוכר", "1 1/2 כוס סוכר"),                 # fraction -> mixed
    ("1/3 כוס שמן", "2/3 כוס שמן"),
    ("כף מלח גס", "×2 כף מלח גס"),                      # nothing to multiply
]


def check_python():
    fails = []
    for src, want in CASES:
        got = scaling.scale_ingredients([src], 2)[0]
        if got != want:
            fails.append((src, want, got))
    return fails


def check_js():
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
        pg.goto("http://localhost:8000/")      # same origin so the script loads
        pg.set_content(html)
        pg.add_script_tag(url="/static/js/scale.js")
        # set_content fires DOMContentLoaded before the script attaches.
        pg.evaluate("() => document.dispatchEvent(new Event('DOMContentLoaded'))")
        pg.click(".scalebtn")
        got = pg.evaluate(
            "() => [...document.querySelectorAll('#ingList li')].map(l => l.textContent.trim())")
        b.close()
    return [(src, want, have) for (src, want), have in zip(CASES, got) if have != want]


def main():
    failed = 0
    for name, fails in (("python", check_python()), ("javascript", check_js())):
        if fails:
            failed += len(fails)
            print(f"{name}: {len(fails)} failure(s)")
            for src, want, got in fails:
                print(f"  {src}\n     want: {want}\n     got : {got}")
        else:
            print(f"{name}: {len(CASES)}/{len(CASES)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
