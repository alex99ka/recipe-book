"""Replace the photo of every recipe imported from a video with the video's thumbnail.

    docker exec recipe-server python backfill_thumbnails.py [--dry-run]
"""
import argparse

import mealie_client
import video


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    done = failed = 0
    for r in mealie_client.list_all_recipes():
        url = (r.get("orgURL") or "").strip()
        if not video.is_video_url(url):
            continue
        try:
            meta = video.fetch_metadata(url)
        except Exception as e:  # yt-dlp/oEmbed failures: report and go on
            print(f"  ! {r['name']}: {str(e)[:120]}")
            failed += 1
            continue
        if args.dry_run:
            ok = bool(meta.get("thumbnail"))
        else:
            ok = video.attach_thumbnail(r["slug"], meta)
        print(f"  {'+' if ok else '!'} {r['name']}")
        done += ok
        failed += not ok
    print(f"{done} updated, {failed} failed" + (" (dry run)" if args.dry_run else ""))


if __name__ == "__main__":
    main()
