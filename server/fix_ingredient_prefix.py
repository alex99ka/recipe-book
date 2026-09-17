"""Strip the stray quantity prefix from imported recipes.

fill_recipe used to store each ingredient with quantity=1. Mealie renders a
non-zero quantity in front of the text, so "300 גרם טופו" displayed as
"1 300 גרם טופו" on every recipe created by the importers. The fix is
quantity=0 plus disableAmount, since our lines already carry their own amounts.

This repairs recipes created before that fix. It reads each ingredient's stored
note rather than the rendered display string, so it corrects the setting without
trying to un-mangle text.

    docker exec recipe-server python fix_ingredient_prefix.py [--dry-run]
"""
import argparse
import sys

import mealie_client as mc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    fixed = skipped = failed = 0
    for summary in mc.list_all_recipes():
        try:
            r = mc.get_recipe(summary["slug"])
        except Exception:
            failed += 1
            continue

        ings = r.get("recipeIngredient") or []
        # Only touch recipes our importers created. Those store the whole line
        # as plain text with no parsed food/unit; Mealie's own scraper parses
        # ingredients into quantity+unit+food and leaves only a remainder in the
        # note. Zeroing the quantity on a scraped recipe would discard its real
        # amounts — "2 pounds wings" would become "or a mixture of drums and
        # flats".
        plain = ings and all(
            not i.get("food") and not i.get("unit") and
            (i.get("note") or "").strip() for i in ings
        )
        needs = any((i.get("quantity") or 0) != 0 for i in ings)
        disabled = ((r.get("settings") or {}).get("disableAmount") is True)
        if not plain or (not needs and disabled):
            skipped += 1
            continue

        if args.dry_run:
            before = ings[0].get("note") or ings[0].get("originalText") or ""
            print(f"  would fix: {r['name'][:40]:42} first: {before[:38]}")
            fixed += 1
            continue

        for i in ings:
            i["quantity"] = 0
            # Keep whichever text we actually stored; display is derived.
            i["note"] = i.get("note") or i.get("originalText") or ""
        settings = r.get("settings") or {}
        settings["disableAmount"] = True
        r["settings"] = settings
        try:
            resp = mc._session.put(
                f"{mc.MEALIE_URL}/api/recipes/{summary['slug']}", json=r, timeout=30)
            resp.raise_for_status()
            fixed += 1
        except Exception as e:
            print(f"  ! {r['name'][:40]}: {type(e).__name__}: {e}")
            failed += 1

    print(f"\nfixed {fixed}, already fine {skipped}, failed {failed}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
