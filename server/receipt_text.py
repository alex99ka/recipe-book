"""Pull readable text out of an uploaded receipt — PDF, DOCX or image.

Split from ai.py on purpose: PDFs and DOCX files carry their text already and
reading it locally costs nothing, so only the cases that genuinely need a model
(photographs, and scans with no text layer) go on to Claude. That keeps the
per-receipt API cost near zero for anything emailed as a real document.
"""
import io
import re
import zipfile
from pathlib import Path
from typing import Optional

IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}
# What Claude's vision input accepts; a GIF or a BMP gets converted first.
VISION_TYPES = {"image/jpeg", "image/png", "image/webp"}

ALLOWED_SUFFIXES = {".pdf", ".docx", ".jpg", ".jpeg", ".png", ".webp", ".gif",
                    ".heic", ".bmp", ".tif", ".tiff"}


def media_type_for(filename: str, given: str = "") -> str:
    """Trust the extension over the browser's Content-Type.

    Phones upload photos with all sorts of declared types (and sometimes
    `application/octet-stream`), and the extension is what the user sees.
    """
    suffix = Path(filename or "").suffix.lower()
    by_suffix = {
        ".pdf": "application/pdf",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
        ".webp": "image/webp", ".gif": "image/gif", ".bmp": "image/bmp",
        ".heic": "image/heic", ".tif": "image/tiff", ".tiff": "image/tiff",
    }
    return by_suffix.get(suffix) or given or "application/octet-stream"


def is_image(media_type: str) -> bool:
    return (media_type or "").startswith("image/")


def _pdf_text(data: bytes) -> str:
    try:
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(data))
        return "\n".join((page.extract_text() or "") for page in reader.pages)
    except Exception:
        return ""


def _docx_text(data: bytes) -> str:
    """Text from a .docx.

    Read straight out of the zip rather than through python-docx: a .docx is an
    OOXML zip, the paragraph text is all in `word/document.xml`, and this needs
    no dependency and cannot fail on an unusual style definition. Tables and
    headers come along for free because their text is in the same part.
    """
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = [n for n in ("word/document.xml",) if n in z.namelist()]
            xml = b"".join(z.read(n) for n in names).decode("utf-8", "ignore")
    except (zipfile.BadZipFile, KeyError, OSError):
        return ""
    # Paragraph and row ends become newlines so lines don't run together.
    xml = re.sub(r"</w:(p|tr)>", "\n", xml)
    xml = re.sub(r"<w:tab[^>]*/>", "\t", xml)
    return re.sub(r"\s*\n\s*", "\n", re.sub(r"<[^>]+>", "", xml)).strip()


def pdf_first_image(data: bytes) -> Optional[tuple[bytes, str]]:
    """The largest embedded image on the PDF's first page, for a scanned receipt.

    A scan is usually one full-page JPEG with no text layer, so the page's
    biggest image *is* the receipt. Uses pypdf's own `page.images` rather than
    rasterising, because rasterising needs poppler, which is not installed and
    is not worth installing for this.
    """
    try:
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(data))
        best = None
        for page in reader.pages[:2]:
            for image in page.images:
                size = len(image.data or b"")
                if size > 8_000 and (best is None or size > len(best.data)):
                    best = image
        if best is None:
            return None
        kind = "image/png" if (best.name or "").lower().endswith(".png") else "image/jpeg"
        return best.data, kind
    except Exception:
        return None


def to_vision_image(data: bytes, media_type: str) -> Optional[tuple[bytes, str]]:
    """The bytes to hand Claude, converting formats it won't take.

    HEIC (what an iPhone produces by default), BMP and TIFF are all common from
    a phone or a scanner and none are accepted, so they go through Pillow.
    """
    if media_type in VISION_TYPES:
        return data, media_type
    try:
        from PIL import Image
        img = Image.open(io.BytesIO(data))
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        # Downscale: a 12MP phone photo of a receipt costs tokens for detail no
        # model needs to read printed text.
        img.thumbnail((1600, 1600))
        out = io.BytesIO()
        img.save(out, format="JPEG", quality=85)
        return out.getvalue(), "image/jpeg"
    except Exception:
        return None


def extract(filename: str, media_type: str, data: bytes) -> tuple[str, Optional[tuple[bytes, str]]]:
    """Return (text, image_for_vision).

    `text` is whatever could be read locally and is empty for a photograph.
    `image_for_vision` is set when a model is the only way to read this file —
    a photo, or a PDF with no text layer — and None when the text above is
    already the whole story.
    """
    media_type = media_type or media_type_for(filename)
    if is_image(media_type):
        return "", to_vision_image(data, media_type)
    if media_type == "application/pdf":
        text = _pdf_text(data)
        # A text layer of a few stray characters means a scan whose OCR failed
        # or was never run — treat it as an image rather than "has text".
        if len(text.strip()) >= 40:
            return text, None
        return text, pdf_first_image(data)
    if media_type.endswith("wordprocessingml.document"):
        return _docx_text(data), None
    return "", None
