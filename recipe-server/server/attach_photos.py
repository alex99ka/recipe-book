"""Attach cookbook photographs to the recipes they belong to.

The web app's card layout is built around imagery, and recipes imported from a
PDF arrive with none — every card falls back to a placeholder. The photographs
are in the book; they just were not carried across.

The layout convention does the matching: in this cookbook a full-page photograph
precedes each recipe page. So a recipe is located by finding the page whose text
contains its title, and its photo is the page before. Each photo page is claimed
by exactly one recipe, so two recipes cannot end up sharing an image.

Takes the mapping produced alongside it (photo_map.json: slug, page, photo) and
uploads each image to Mealie.

    docker exec -i recipe-server python attach_photos.py /books/<file>.pdf - < photo_map.json
"""
import argparse
import io
import json
import sys

from pypdf import PdfReader
from PIL import Image

import mealie_client as mc

# Below this a "photo" is a logo or an icon, not a dish.
MIN_IMAGE_BYTES = 40_000
# Mealie regenerates its own thumbnails, so there is no point uploading a 1.6MB
# original; this keeps the upload quick without visible loss on a phone.
MAX_EDGE = 1400


def largest_image(page):
    try:
        imgs = [im for im in page.images if len(im.data) > MIN_IMAGE_BYTES]
    except Exception:
        return None
    if not imgs:
        return None
    return max(imgs, key=lambda im: len(im.data))


def to_jpeg(data: bytes) -> bytes:
    img = Image.open(io.BytesIO(data))
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    if max(img.size) > MAX_EDGE:
        img.thumbnail((MAX_EDGE, MAX_EDGE), Image.LANCZOS)
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=86, optimize=True)
    return out.getvalue()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf")
    ap.add_argument("mapping", help='JSON file, or "-" for stdin')
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    raw = sys.stdin.read() if args.mapping == "-" else open(args.mapping, encoding="utf-8").read()
    mapping = json.loads(raw)
    reader = PdfReader(args.pdf)

    done = missing = failed = 0
    for entry in mapping:
        page_no = entry.get("photo")
        if not page_no or page_no > len(reader.pages):
            missing += 1
            continue
        im = largest_image(reader.pages[page_no - 1])
        if im is None:
            print(f"  - no usable image on page {page_no}: {entry['name'][:40]}")
            missing += 1
            continue

        if args.dry_run:
            print(f"  + would attach p{page_no} ({len(im.data)//1024}KB) -> {entry['name'][:44]}")
            done += 1
            continue

        try:
            jpeg = to_jpeg(im.data)
            resp = mc._session.put(
                f"{mc.MEALIE_URL}/api/recipes/{entry['slug']}/image",
                files={"image": ("photo.jpg", jpeg, "image/jpeg")},
                data={"extension": "jpg"},
                timeout=90,
            )
            resp.raise_for_status()
            done += 1
            print(f"  + {entry['name'][:44]}  ({len(jpeg)//1024}KB)")
        except Exception as e:
            failed += 1
            print(f"  ! {entry['name'][:40]}: {type(e).__name__}: {str(e)[:90]}")

    print(f"\nattached {done}, no image {missing}, failed {failed}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
