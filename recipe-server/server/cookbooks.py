"""Cookbook registry: the tag each cookbook's recipes carry, a cover image,
and a stable URL slug for /cookbook/{slug}.

Covers were pulled from each PDF once (the largest embedded image among its
first few pages — the same technique as extract_photos.py, this time aimed
at the book itself rather than a recipe), by hand, in server/static/covers/.
Not every cookbook had one worth using (ויאטנם סדנת בישול's PDF is a 2-page
handout with no real photo in it) — those get no cover, and the page falls
back to a plain colored header rather than a broken image.

Anything not tagged with one of these belongs to the virtual "recipes from
the internet" bucket — video imports, URL scrapes, and hand-typed recipes.
"""

INTERNET_SLUG = "internet"

COOKBOOKS = [
    {"slug": "vegan-easy", "tag": "טבעונות בקלות", "title": "טבעונות בקלות",
     "cover": "/static/covers/vegan-easy.jpg"},
    {"slug": "tvoni-vtaim", "tag": "טבעוני וטעים", "title": "טבעוני וטעים",
     "cover": "/static/covers/tvoni-vtaim.jpg"},
    {"slug": "thailand", "tag": "סדנת תאילנד", "title": "סדנת תאילנד",
     "cover": "/static/covers/thailand.jpg"},
    {"slug": "vietnam", "tag": "סדנת ויאטנם", "title": "סדנת ויאטנם",
     "cover": None},
    {"slug": "ramen-meat", "tag": "ראמן בשרי", "title": "ראמן בשרי",
     "cover": "/static/covers/ramen-meat.jpg"},
    {"slug": "ramen-vegan", "tag": "ראמן טבעוני", "title": "ראמן טבעוני",
     "cover": "/static/covers/ramen-vegan.jpg"},
    {"slug": INTERNET_SLUG, "tag": None, "title": "מתכונים מהאינטרנט",
     "cover": None},
]

BY_SLUG = {b["slug"]: b for b in COOKBOOKS}
TAGS = {b["tag"] for b in COOKBOOKS if b["tag"]}
