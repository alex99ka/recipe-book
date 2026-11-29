"""Record recipes that are already in Hebrew, so nothing ever re-translates them.

The cookbook imports put Hebrew straight into Mealie — title, ingredients and
steps all written in Hebrew to begin with. Those recipes still had no row in the
translations table, which meant the first time one was put on the panel the
server would ship it to the Claude API to be "translated" from Hebrew into
Hebrew: a minute of waiting and a bill, for a copy.

This copies their existing content into the cache instead, keyed on Mealie's
`updatedAt` exactly as ai.py would key it, so _ensure_translated is satisfied
and the API is never called for them.

Only touches recipes whose content is genuinely Hebrew (see _is_hebrew) and that
have no translation yet — anything in another language still belongs on the
translation path.

    docker exec recipe-server python adopt_hebrew.py --dry-run
    docker exec recipe-server python adopt_hebrew.py
"""
import re
import sys

import db
import mealie_client

_HEBREW = re.compile(r"[֐-׿]")
_LATIN = re.compile(r"[A-Za-z]")


def _is_hebrew(text: str) -> bool:
    """Hebrew enough to serve as-is.

    A ratio rather than "contains Hebrew": several of these recipes carry a
    stray Latin word (a brand, a cheese name), and a couple of letters should
    not disqualify 600 Hebrew ones. The threshold is deliberately lopsided —
    getting this wrong in the other direction would park an English recipe on
    the panel permanently.
    """
    hebrew = len(_HEBREW.findall(text))
    latin = len(_LATIN.findall(text))
    return hebrew > 50 and hebrew > latin * 3


def _servings(recipe: dict) -> str:
    """Mealie stores servings as a float; "4.0" reads wrong beside Hebrew."""
    raw = str(recipe.get("recipeServings") or "").strip()
    if raw.endswith(".0"):
        raw = raw[:-2]
    return "" if raw in ("0", "") else raw


def main(argv):
    dry_run = "--dry-run" in argv
    db.pool.open(wait=True)
    have = {r["mealie_slug"] for r in db.list_translations()}

    adopted = skipped = 0
    for summary in mealie_client.list_all_recipes():
        slug = summary["slug"]
        if slug in have:
            continue
        recipe = mealie_client.get_recipe(slug)
        ingredients = mealie_client.ingredient_lines(recipe)
        steps = mealie_client.instruction_lines(recipe)
        if not ingredients or not steps:
            print(f"skip   {slug} — empty recipe")
            skipped += 1
            continue
        if not _is_hebrew(" ".join([recipe["name"]] + ingredients + steps)):
            print(f"skip   {slug} — not Hebrew, leave it for translation")
            skipped += 1
            continue

        print(f'{"would adopt" if dry_run else "adopt      "} {slug} -> {recipe["name"]}')
        if not dry_run:
            db.upsert_translation(
                slug,
                recipe["name"],
                "\n".join(ingredients),
                "\n".join(steps),
                _servings(recipe),
                str(recipe.get("totalTime") or "").strip(),
                recipe.get("updatedAt") or recipe.get("dateUpdated"),
            )
        adopted += 1

    print(f"\n{adopted} adopted, {skipped} skipped"
          + (" (dry run — nothing changed)" if dry_run else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
