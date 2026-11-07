"""Pull the text of a recipe out of a short cooking video (TikTok, Reels, Shorts).

Deliberately tries the cheap sources first. A TikTok recipe almost always has
the ingredients in the caption, and many have auto-generated subtitles; both are
plain metadata that yt-dlp can fetch without downloading a single video frame.
Only when there is too little text to work with does this fall back to pulling
the audio and transcribing it, which is far slower on a Pi.

The original URL is kept and stored on the recipe, so the video is always one
tap away from the written version.
"""
import json
import re
import subprocess
import tempfile
from pathlib import Path

import requests

import mealie_client

# A phone user-agent: short links resolve and pages behave more predictably
# than they do for an obvious bot.
_UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
       "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")

# Enough characters to plausibly contain a recipe. Below this, a caption is
# usually just a title and some hashtags.
MIN_USEFUL_CHARS = 220

SUPPORTED = ("tiktok.com", "instagram.com", "youtube.com", "youtu.be", "facebook.com")


def is_video_url(url: str) -> bool:
    return any(host in (url or "").lower() for host in SUPPORTED)


def _run(args: list[str], timeout: int = 180) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout)


def resolve(url: str) -> str:
    """Follow share-link redirects (vt.tiktok.com/... -> the real video URL)."""
    try:
        r = requests.get(url, allow_redirects=True, timeout=25,
                         headers={"User-Agent": _UA})
        return r.url.split("?")[0]
    except requests.RequestException:
        return url


def tiktok_oembed(url: str) -> dict:
    """Caption and author via TikTok's public oEmbed endpoint.

    This is the reliable route for TikTok. yt-dlp's extractor breaks whenever
    TikTok changes its internals (it fails on this account outright), and
    loading the page in a browser just hits a login wall. oEmbed needs no auth,
    no key, and returns the caption in `title` — which for a recipe video is
    where the ingredients and method actually live.
    """
    full = resolve(url)
    r = requests.get("https://www.tiktok.com/oembed", params={"url": full},
                     timeout=25, headers={"User-Agent": _UA})
    r.raise_for_status()
    d = r.json()
    return {
        "title": (d.get("title") or "").strip(),
        "description": "",
        "uploader": (d.get("author_name") or "").strip(),
        "duration": None,
        "url": full,
        "thumbnail": d.get("thumbnail_url") or "",
    }


def fetch_metadata(url: str) -> dict:
    """Title, description and uploader, without downloading the video."""
    if "tiktok.com" in url.lower():
        try:
            meta = tiktok_oembed(url)
            if meta["title"]:
                return meta
        except requests.RequestException:
            pass  # fall through to yt-dlp
    proc = _run(["yt-dlp", "--dump-single-json", "--no-warnings",
                 "--no-playlist", "--skip-download", url])
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip()[:300] or "yt-dlp failed")
    data = json.loads(proc.stdout)
    return {
        "title": (data.get("title") or "").strip(),
        "description": (data.get("description") or "").strip(),
        "uploader": (data.get("uploader") or data.get("channel") or "").strip(),
        "duration": data.get("duration"),
        "url": data.get("webpage_url") or url,
        "thumbnail": data.get("thumbnail") or "",
    }


def attach_thumbnail(slug: str, meta: dict) -> bool:
    """Make the video's thumbnail the recipe photo. Best-effort: False if the
    video has none or it can't be fetched or saved."""
    if not meta.get("thumbnail"):
        return False
    try:
        r = requests.get(meta["thumbnail"], timeout=25, headers={"User-Agent": _UA})
        r.raise_for_status()
        ext = {"image/png": "png", "image/webp": "webp"}.get(
            r.headers.get("Content-Type", "").split(";")[0], "jpg")
        mealie_client.set_recipe_image(slug, r.content, f"thumbnail.{ext}")
        return True
    except requests.RequestException:
        return False


def fetch_subtitles(url: str) -> str:
    """Auto-generated or uploaded subtitles, flattened to plain text."""
    with tempfile.TemporaryDirectory() as tmp:
        proc = _run(["yt-dlp", "--skip-download", "--no-warnings",
                     "--write-auto-subs", "--write-subs",
                     # ".*" would also pull ~150 auto-translated tracks and get rate-limited;
                     # "-orig" is the video's own spoken language.
                     "--sub-format", "vtt", "--sub-langs", "en,he,.*-orig",
                     "-o", str(Path(tmp) / "sub"), url])
        if proc.returncode != 0:
            return ""
        text = []
        for f in Path(tmp).glob("*.vtt"):
            text.append(_vtt_to_text(f.read_text(encoding="utf-8", errors="replace")))
        return "\n".join(t for t in text if t)


def _vtt_to_text(vtt: str) -> str:
    """Strip WebVTT timing and markup, and collapse the repeated lines that
    rolling auto-captions produce."""
    out, seen = [], set()
    for raw in vtt.splitlines():
        line = raw.strip()
        if (not line or line.startswith(("WEBVTT", "Kind:", "Language:", "NOTE"))
                or "-->" in line or line.isdigit()):
            continue
        line = re.sub(r"<[^>]+>", "", line).strip()
        if line and line not in seen:
            seen.add(line)
            out.append(line)
    return "\n".join(out)


def transcribe_audio(url: str, model_size: str = "base") -> str:
    """Last resort: download the audio and transcribe it locally.

    Only reached when caption and subtitle text are too thin, because this is
    the slow path — on a Pi it runs at roughly real time, and it pulls in a
    sizeable model. Returns "" if the transcription stack is unavailable, so a
    missing optional dependency degrades to a clear error rather than a crash.
    """
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        return ""
    with tempfile.TemporaryDirectory() as tmp:
        audio = Path(tmp) / "audio.m4a"
        proc = _run(["yt-dlp", "-f", "bestaudio", "--no-warnings",
                     "-o", str(audio), url], timeout=300)
        if proc.returncode != 0 or not audio.exists():
            return ""
        model = WhisperModel(model_size, device="cpu", compute_type="int8")
        segments, _ = model.transcribe(str(audio), vad_filter=True)
        return " ".join(seg.text.strip() for seg in segments)


def gather_text(url: str) -> tuple[str, dict]:
    """Everything readable about a video, cheapest source first.

    Returns (text, metadata). The caller decides whether there is enough to
    parse a recipe from.
    """
    meta = fetch_metadata(url)
    parts = [meta["title"], meta["description"]]

    if len("\n".join(p for p in parts if p)) < MIN_USEFUL_CHARS:
        subs = fetch_subtitles(url)
        if subs:
            parts.append(subs)

    text = "\n\n".join(p for p in parts if p)
    if len(text) < MIN_USEFUL_CHARS:
        spoken = transcribe_audio(url)
        if spoken:
            text = text + "\n\n" + spoken
    return text.strip(), meta
