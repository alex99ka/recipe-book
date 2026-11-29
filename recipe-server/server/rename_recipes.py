"""Rename recipes in Mealie and carry their stored Hebrew across with them.

Mealie derives a recipe's slug from its name and **re-slugs on rename**: PUT a
new name and the old slug immediately 404s. That matters here because the
translations table is keyed by slug, so a plain rename silently orphans the
Hebrew — the recipe reappears as untranslated and the next time it is put on the
panel the server pays for a translation it already has.

So renaming is not a one-line job, and it does not belong in the web app's edit
form. This script does the whole move: rename, follow the recipe by its (stable)
id to its new slug, re-file the translation under that slug with a fresh
`updatedAt`, and delete the stale row.

Input is a JSON list of {"slug", "name", "title_he"} — the current slug, the new
Mealie name, and the new Hebrew title. `title_he` may be omitted to keep the
existing one.

    docker exec recipe-server python rename_recipes.py data/ramen_pairs.json --dry-run
    docker exec recipe-server python rename_recipes.py data/ramen_pairs.json
"""
import json
import sys

import db
import mealie_client as mc


def _find_by_id(recipe_id: str):
    for r in mc.list_all_recipes():
        if r.get("id") == recipe_id:
            return r
    return None


def main(argv):
    args = [a for a in argv if not a.startswith("--")]
    dry_run = "--dry-run" in argv
    if not args:
        print(__doc__)
        return 2

    with open(args[0], encoding="utf-8") as fh:
        wanted = json.load(fh)

    db.pool.open(wait=True)
    done = failed = 0
    for item in wanted:
        slug, new_name = item["slug"], item["name"]
        try:
            recipe = mc.get_recipe(slug)
        except Exception as e:
            print(f"FAIL  {slug} — cannot read from Mealie: {e}")
            failed += 1
            continue

        # The translation may be filed under a slug the recipe no longer has,
        # if a previous rename was interrupted part way through. Fall back to
        # the key named in the file so the Hebrew is never lost.
        row = db.get_translation(slug) or db.get_translation(item.get("was", slug))
        if row is None:
            print(f"FAIL  {slug} — no stored translation to carry across")
            failed += 1
            continue

        title_he = item.get("title_he") or row["title_he"]
        print(f'{"would rename" if dry_run else "rename      "} {slug}\n'
              f'    name : {recipe["name"]!r} -> {new_name!r}\n'
              f'    hebrew: {row["title_he"]!r} -> {title_he!r}')
        if dry_run:
            done += 1
            continue

        recipe["name"] = new_name
        resp = mc._session.put(f"{mc.MEALIE_URL}/api/recipes/{slug}", json=recipe, timeout=30)
        resp.raise_for_status()

        moved = _find_by_id(recipe["id"])
        if moved is None:
            print(f"FAIL  {slug} — renamed but cannot find it again by id")
            failed += 1
            continue
        new_slug = moved["slug"]
        fresh = mc.get_recipe(new_slug)

        db.upsert_translation(
            new_slug, title_he, row["ingredients_he"], row["steps_he"],
            row["servings"], row["time_minutes"],
            fresh.get("updatedAt") or fresh.get("dateUpdated"),
        )
        for stale in {slug, item.get("was", slug)} - {new_slug}:
            db.delete_translation(stale)
        print(f"    slug : {slug} -> {new_slug}")
        done += 1

    print(f"\n{done} renamed, {failed} failed"
          + (" (dry run — nothing changed)" if dry_run else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
