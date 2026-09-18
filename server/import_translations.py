"""Load hand-written Hebrew translations into the cache.

Most recipes reach the display through ai.py, which calls the Claude API the
first time a recipe is shown. That path is for recipes added through the web
app. Recipes imported in bulk — a cookbook PDF, a workshop booklet — get their
Hebrew written by hand instead and loaded here, so the API is not billed for
work already done.

The row is keyed on Mealie's `updatedAt` exactly as ai.py would key it, which
is what makes the translation stick: _ensure_translated only re-translates when
that value changes, so a recipe loaded here is never sent to the API at all
unless someone edits it in Mealie afterwards.

    docker exec recipe-server python import_translations.py data/hebrew_translations.json --dry-run
    docker exec recipe-server python import_translations.py data/hebrew_translations.json

Refuses to overwrite an existing translation unless --force is given: the point
is to fill gaps, not to quietly replace work that is already there.
"""
import json
import sys

import db
import mealie_client


def main(argv):
    args = [a for a in argv if not a.startswith("--")]
    flags = {a for a in argv if a.startswith("--")}
    if not args:
        print(__doc__)
        return 2
    dry_run = "--dry-run" in flags
    force = "--force" in flags

    with open(args[0], encoding="utf-8") as fh:
        items = json.load(fh)

    db.pool.open(wait=True)
    written = skipped = failed = 0
    for item in items:
        slug = item["slug"]
        existing = db.get_translation(slug)
        if existing and not force:
            print(f"skip    {slug} — already translated")
            skipped += 1
            continue
        try:
            recipe = mealie_client.get_recipe(slug)
        except Exception as e:
            print(f"FAIL    {slug} — not in Mealie: {e}")
            failed += 1
            continue
        updated_at = recipe.get("updatedAt") or recipe.get("dateUpdated")

        # A translation with the wrong number of lines silently drops or invents
        # an ingredient, which is the one error here that changes what goes in a
        # pot. Check it against Mealie rather than trusting the file.
        n_ing = len(mealie_client.ingredient_lines(recipe))
        n_step = len(mealie_client.instruction_lines(recipe))
        if (n_ing, n_step) != (len(item["ingredients"]), len(item["steps"])):
            print(f"FAIL    {slug} — {n_ing}/{n_step} in Mealie but "
                  f"{len(item['ingredients'])}/{len(item['steps'])} in the file")
            failed += 1
            continue

        action = "would write" if dry_run else "write  "
        print(f"{action} {slug} -> {item['title_he']}")
        if not dry_run:
            db.upsert_translation(
                slug,
                item["title_he"],
                "\n".join(item["ingredients"]),
                "\n".join(item["steps"]),
                item.get("servings", ""),
                item.get("time", ""),
                updated_at,
            )
        written += 1

    print(f"\n{written} written, {skipped} skipped, {failed} failed"
          + (" (dry run — nothing changed)" if dry_run else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
