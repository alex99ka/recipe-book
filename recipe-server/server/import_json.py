"""Create recipes in Mealie from a JSON file, with no API calls.

The route for recipes parsed in conversation rather than by the server. When
cookbooks or photos are handed over in chat, the parsing happens there — paying
the model twice for the same reading is pointless — and the result arrives here
as structured JSON.

Expected shape (a list, or {"recipes": [...]}):

    [
      {
        "title": "שניצל טופו",
        "ingredients": ["300 גרם טופו קשה", "1/4 כוס רוטב סויה"],
        "steps": ["חותכים את הטופו לפרוסות", "..."],
        "servings": "4",            # optional
        "total_time": "45 דקות",    # optional
        "owner": "אלכס",            # optional
        "tags": ["טבעוני", "אסייתי"],   # optional
        "category": "מנה עיקרית",   # optional
        "source": "טבעוני וטעים",   # optional - the book or video it came from
        "source_url": "https://..." # optional
      }
    ]

Only `title` and `ingredients` are required. Existing titles are skipped, so
re-running is safe.

    docker exec -i recipe-server python import_json.py - < recipes.json
"""
import argparse
import json
import sys

import mealie_client as mc
from import_cookbooks import normalise


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("path", help='JSON file, or "-" for stdin')
    ap.add_argument("--owner", default="", help="applied when a recipe omits one")
    ap.add_argument("--source", default="", help="applied when a recipe omits one")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    raw = sys.stdin.read() if args.path == "-" else open(args.path, encoding="utf-8").read()
    data = json.loads(raw)
    recipes = data.get("recipes", data) if isinstance(data, dict) else data

    existing = {normalise(r["name"]) for r in mc.list_all_recipes()}
    created = skipped = failed = 0

    for r in recipes:
        title = (r.get("title") or "").strip()
        ingredients = [i for i in (r.get("ingredients") or []) if str(i).strip()]
        if not title or not ingredients:
            print(f"  ! skipping entry with no title or ingredients: {str(r)[:60]}")
            failed += 1
            continue
        if normalise(title) in existing:
            print(f"  - already there: {title}")
            skipped += 1
            continue

        tags = list(r.get("tags") or [])
        owner = (r.get("owner") or args.owner).strip()
        if owner:
            tags.append(owner)
        source = (r.get("source") or args.source).strip()
        if source:
            tags.append(source)
        cats = [r["category"]] if r.get("category") else []

        if args.dry_run:
            print(f"  + would add: {title} ({len(ingredients)} ingredients, "
                  f"{len(r.get('steps') or [])} steps) tags={tags}")
            created += 1
            existing.add(normalise(title))
            continue

        try:
            slug = mc.create_recipe(title)
            mc.fill_recipe(slug, ingredients, r.get("steps") or [],
                           str(r.get("servings") or ""), str(r.get("total_time") or ""))
            if tags or cats:
                mc.set_organizers(slug, tags, cats)
            if r.get("source_url"):
                mc.set_source_url(slug, r["source_url"])
            existing.add(normalise(title))
            created += 1
            print(f"  + {title}")
        except Exception as e:
            print(f"  ! failed {title}: {type(e).__name__}: {e}")
            failed += 1

    print(f"\ncreated {created}, skipped {skipped}, failed {failed}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
