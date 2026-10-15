"""One-time move of the existing recipe book into your household's book.

Every recipe already in Mealie becomes part of the book of your to-do household,
and that book is recorded as the home for recipes added outside the app (the LAN
web pages, Mealie itself), so they show up in the app too.

Prices, ratings and translations are keyed by recipe and need no change: each
recipe now belongs to exactly one book.

Run inside the recipe-server container on the Pi:

    docker compose exec recipe-server python migrate_books.py            # dry run
    docker compose exec recipe-server python migrate_books.py --apply

It uses the first uid in ADMIN_UIDS. If you are in several households, it lists
them and asks for --household <id>. Safe to run twice.
"""
import argparse
import sys

import accounts
import books
import db
import mealie_client


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--uid", help="your Firebase uid (default: first in ADMIN_UIDS)")
    p.add_argument("--household", help="household id, if you are in more than one")
    p.add_argument("--apply", action="store_true", help="write the changes (default: dry run)")
    args = p.parse_args(argv)

    uid = args.uid or next(iter(sorted(accounts.ADMIN_UIDS)), None)
    if not uid:
        print("No uid: pass --uid or set ADMIN_UIDS in .env.")
        return 2

    households = accounts.households_for(uid)
    if args.household:
        households = [h for h in households if h.id == args.household]
    if not households:
        print(f"{uid} is in no household{' with that id' if args.household else ''}. "
              "Create one in the to-do app first.")
        return 2
    if len(households) > 1:
        print("You are in several households; choose one with --household:")
        for h in households:
            print(f"  {h.id}  {h.name}  ({len(h.member_uids)} members)")
        return 2
    h = households[0]
    key = books.household_key(h)

    db.init_db()
    books.init_schema()
    recipes = mealie_client.list_all_recipes()
    owned = books.owned_ids()
    todo = [r for r in recipes if r.get("id") and r["id"] not in owned]

    print(f"Household: {h.name} ({h.id}), book key {key}")
    print(f"Mealie recipes: {len(recipes)}; already in a book: {len(recipes) - len(todo)}; "
          f"to assign: {len(todo)}")
    if not args.apply:
        print("Dry run. Re-run with --apply to write.")
        return 0

    books.ensure_book(key, "household", h.name or "הבית")
    for r in todo:
        books.add_recipe(r["id"], r["slug"], key, uid)
    db.set_state("orphan_book", key)
    print(f"Done: {len(todo)} recipes assigned; new recipes from the web pages go to this book.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
