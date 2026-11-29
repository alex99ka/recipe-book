"""Bulk-import recipes from cookbook PDFs into Mealie.

Run inside the recipe-server container, with the PDFs mounted:

    docker exec recipe-server python import_cookbooks.py /books --owner אלכס

Pages are grouped into overlapping chunks and each chunk is read by Claude.
The overlap matters: a recipe that straddles a chunk boundary is skipped by the
chunk that only sees half of it, and picked up whole by its neighbour. Titles
are de-duplicated afterwards, which also absorbs the overlap.

Safe to re-run: recipes already present in Mealie (by title) are skipped, so an
interrupted import can simply be started again.
"""
import argparse
import sys
import time
import unicodedata
from pathlib import Path

from pypdf import PdfReader

import ai
import mealie_client

# Chunk size is a balance: large enough that whole recipes fit inside one chunk,
# small enough that the model reliably returns every recipe rather than
# truncating a long list.
PAGES_PER_CHUNK = 8
CHUNK_OVERLAP = 1
MIN_PAGE_CHARS = 40   # photo-only pages carry no text worth sending

# Every imported recipe gets a tag naming the book it came from, so you can ask
# "what was in the Thai class?" later. Filenames make poor labels, so the known
# ones are mapped to something readable; anything else falls back to its stem.
SOURCE_NAMES = {
    "ספר_מתכונים": "טבעוני וטעים",
    "Thailand Cooking class": "סדנת תאילנד",
    "Thailand Cooking class ": "סדנת תאילנד",
    "ויאטנם סדנת בישול": "סדנת ויאטנם",
    "Vegan Ramen recipe": "ראמן טבעוני",
    "meat Ramen recipe": "ראמן בשרי",
    # Imported by hand in-chat (server/do_import.py, not this script), so the
    # key here is just the PDF's own filename stem for consistency — only the
    # value matters, since that's what _source_books() reads.
    "טבעונות בקלות- 100 המתכונים המנצחים של קוקי כיף": "טבעונות בקלות",
}


def source_tag(pdf: Path) -> str:
    return SOURCE_NAMES.get(pdf.stem.strip(), pdf.stem.strip())


def normalise(title: str) -> str:
    """Compare titles ignoring case, punctuation and Hebrew niqqud."""
    s = unicodedata.normalize("NFKD", title or "").strip().lower()
    return "".join(c for c in s if c.isalnum() or c.isspace()).strip()


def page_texts(pdf: Path) -> list[str]:
    reader = PdfReader(str(pdf))
    return [(p.extract_text() or "").strip() for p in reader.pages]


def chunks(pages: list[str]) -> list[str]:
    useful = [(i, t) for i, t in enumerate(pages) if len(t) >= MIN_PAGE_CHARS]
    out = []
    step = max(1, PAGES_PER_CHUNK - CHUNK_OVERLAP)
    for start in range(0, len(useful), step):
        group = useful[start:start + PAGES_PER_CHUNK]
        if not group:
            break
        out.append("\n\n".join(t for _, t in group))
        if start + PAGES_PER_CHUNK >= len(useful):
            break
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--owner", default="")
    ap.add_argument("--dry-run", action="store_true",
                    help="list what would be imported without writing to Mealie")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    pdfs = sorted(Path(args.folder).glob("*.pdf"))
    if not pdfs:
        print("no PDFs found in", args.folder)
        return 1

    # Identical files (a duplicated download) would otherwise cost a full pass
    # of API calls to produce recipes that all get discarded as duplicates.
    seen_bytes, unique = set(), []
    for p in pdfs:
        import hashlib
        digest = hashlib.md5(p.read_bytes()).hexdigest()
        if digest in seen_bytes:
            print(f"skip duplicate file: {p.name}")
            continue
        seen_bytes.add(digest)
        unique.append(p)

    existing = {normalise(r["name"]) for r in mealie_client.list_all_recipes()}
    print(f"{len(existing)} recipes already in Mealie\n")

    found, created, skipped = 0, 0, 0
    for pdf in unique:
        pages = page_texts(pdf)
        parts = chunks(pages)
        print(f"=== {pdf.name}: {len(pages)} pages -> {len(parts)} chunks")
        for n, chunk in enumerate(parts, 1):
            try:
                recipes = ai.extract_recipes(chunk)
            except Exception as e:
                print(f"  chunk {n}: FAILED ({type(e).__name__}: {e})")
                continue
            print(f"  chunk {n}: {len(recipes)} recipe(s)")
            for r in recipes:
                found += 1
                key = normalise(r.title)
                if not key or not r.ingredients:
                    continue
                if key in existing:
                    skipped += 1
                    print(f"    - skip (already there): {r.title}")
                    continue
                existing.add(key)
                if args.dry_run:
                    created += 1
                    print(f"    + would add [{source_tag(pdf)}]: {r.title} "
                          f"({len(r.ingredients)} ingredients, {len(r.steps)} steps)")
                    continue
                try:
                    slug = mealie_client.create_recipe(r.title)
                    mealie_client.fill_recipe(slug, r.ingredients, r.steps,
                                              r.servings, r.total_time)
                    tags = [args.owner] if args.owner else []
                    tags.append(source_tag(pdf))
                    try:
                        meta = ai.suggest_metadata(r.title, r.ingredients, r.steps)
                        tags += meta.tags
                        cats = [meta.category] if meta.category else []
                    except Exception:
                        cats = []   # labels are optional; the recipe still imports
                    if tags or cats:
                        mealie_client.set_organizers(slug, tags, cats)
                    created += 1
                    print(f"    + {r.title}")
                except Exception as e:
                    print(f"    ! failed to save {r.title}: {type(e).__name__}: {e}")
                if args.limit and created >= args.limit:
                    print("\nreached --limit")
                    print(f"\nfound {found}, created {created}, skipped {skipped}")
                    return 0
                time.sleep(0.2)   # be gentle on Mealie

    print(f"\nfound {found}, created {created}, skipped {skipped}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
