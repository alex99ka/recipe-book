"""Add a source-book tag to recipes imported before the importer did that.

Reads the log the original import wrote. The log interleaves "=== <file>"
headers with "    + <title>" lines, which is enough to reconstruct which book
each recipe came from without re-reading a single PDF or spending an API call.

    docker exec recipe-server python backfill_sources.py /tmp/import.log [--dry-run]
"""
import argparse
import sys
from pathlib import Path

import import_cookbooks as imp
import mealie_client


def parse_log(path: Path) -> dict[str, str]:
    """Map normalised recipe title -> source book label."""
    mapping, current = {}, None
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("=== ") and ".pdf" in line:
            name = line[4:].split(".pdf")[0]
            current = imp.SOURCE_NAMES.get(name.strip(), name.strip())
        elif current and line.startswith("    + "):
            title = line[6:].strip()
            # The dry-run format prefixes the book and suffixes a count; the
            # real-run format is the bare title. Handle both.
            if title.startswith("would add"):
                title = title.split(":", 1)[-1].strip()
                title = title.rsplit("(", 1)[0].strip()
            mapping[imp.normalise(title)] = current
    return mapping


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("log")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    mapping = parse_log(Path(args.log))
    print(f"{len(mapping)} titles found in the log")
    by_book = {}
    for book in mapping.values():
        by_book[book] = by_book.get(book, 0) + 1
    for book, n in sorted(by_book.items(), key=lambda kv: -kv[1]):
        print(f"  {n:3d}  {book}")
    print()

    known_sources = set(imp.SOURCE_NAMES.values())
    updated = missing = already = 0
    for r in mealie_client.list_all_recipes():
        book = mapping.get(imp.normalise(r["name"]))
        if not book:
            missing += 1
            continue
        tags = mealie_client.names_of(r, "tags")
        if book in tags:
            already += 1
            continue
        # Replace any other source tag rather than accumulating them, in case
        # this is re-run after the mapping changes.
        tags = [t for t in tags if t not in known_sources or t == book]
        tags.append(book)
        if args.dry_run:
            print(f"  would tag: {r['name'][:50]} -> {book}")
        else:
            try:
                mealie_client.set_organizers(
                    r["slug"], tags, mealie_client.names_of(r, "recipeCategory"))
            except Exception as e:
                print(f"  ! {r['name'][:40]}: {type(e).__name__}: {e}")
                continue
        updated += 1

    print(f"\ntagged {updated}, already tagged {already}, "
          f"not in log {missing}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
