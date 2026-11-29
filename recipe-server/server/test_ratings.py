"""Check which star ratings the app accepts: half steps from 0.5 to 5, and
nothing else ("" clears a rating, so it must come back as None).

    docker exec recipe-server python test_ratings.py
"""
import os

# Read at import time; nothing here connects to them.
for k in ("DATABASE_URL", "MEALIE_URL", "MEALIE_API_TOKEN"):
    os.environ.setdefault(k, "http://unused")

from app import parse_stars

for value, want in [("0.5", 0.5), ("4", 4.0), ("4.5", 4.5), ("5", 5.0),
                    ("", None), ("0", None), ("5.5", None), ("3.3", None),
                    ("-1", None), ("abc", None), ("nan", None), ("inf", None)]:
    got = parse_stars(value)
    assert got == want, (value, got, want)
print("ok")
