"""Estimate per-serving nutrition for every recipe that has none yet (all books).

    docker exec recipe-server python backfill_nutrition.py [--dry-run] [--all]

--all re-estimates recipes that already have values. New and edited recipes
get theirs with the Hebrew translation (app._ensure_translated).
"""
import argparse

import app
import db
import mealie_client


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--all", action="store_true")
    args = ap.parse_args()
    db.pool.open(wait=True)
    done = failed = skipped = 0
    for summary in mealie_client.list_all_recipes():
        r = mealie_client.get_recipe(summary["slug"])
        if mealie_client.nutrition_of(r) and not args.all:
            skipped += 1
            continue
        tr = db.get_translation(r["slug"])
        # The Hebrew lines are metric; fall back to the source lines.
        lines = ([x for x in (tr["ingredients_he"] or "").splitlines() if x.strip()] if tr
                 else mealie_client.ingredient_lines(r))
        servings = (tr and tr["servings"]) or str(r.get("recipeServings") or "")
        ok = bool(lines) if args.dry_run else app._estimate_nutrition(r["slug"], lines, servings)
        print(f"  {'+' if ok else '!'} {r['name']}")
        done += ok
        failed += not ok
    print(f"{done} updated, {failed} failed, {skipped} already had values"
          + (" (dry run)" if args.dry_run else ""))


if __name__ == "__main__":
    main()
