"""Uploaded photos and scans -> one JPEG per page in nachweise/.

Phone photos are turned upright by their EXIF orientation (iPhone HEIC included, via
pillow-heif), PDFs are rendered page by page. Large photos are scaled down to keep the data
folder small; the protocol stays readable. A page lying the wrong way can be turned by hand.
"""

from __future__ import annotations

import io
import re
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image, ImageChops, ImageFilter, ImageOps

from . import config as C
from . import store

try:  # iPhone photos (pi-heif = the read-only variant of pillow-heif, without the GPL x265 encoder)
    from pi_heif import register_heif_opener

    register_heif_opener()
    HEIF = True
except ImportError:  # pragma: no cover
    HEIF = False

MAX_SIDE = 2400
NAME = re.compile(r"[0-9a-f]{12}(-\d+)?\.jpg")


class BadFile(ValueError):
    pass


def load_pages(data: bytes, filename: str) -> list[Image.Image]:
    suffix = Path(filename).suffix.lower()
    if suffix not in C.UPLOAD_SUFFIXES:
        raise BadFile(f"{filename}: Dateityp {suffix or '?'} wird nicht unterstützt (PDF, JPG, PNG, HEIC, TIFF).")
    if suffix == ".pdf" or data[:5] == b"%PDF-":
        try:
            pdf = pdfium.PdfDocument(data)
        except pdfium.PdfiumError as e:
            raise BadFile(f"{filename}: PDF lässt sich nicht öffnen ({e}).") from e
        try:
            return [page.render(scale=C.SCAN_DPI / 72).to_pil().convert("RGB") for page in pdf]
        finally:
            pdf.close()
    try:
        im = Image.open(io.BytesIO(data))
    except Exception as e:
        raise BadFile(f"{filename}: Bild lässt sich nicht öffnen.") from e
    if im.format != "TIFF":
        # only TIFF frames are pages - an iPhone JPEG (MPO) carries an HDR gain map as 2nd frame
        return [ImageOps.exif_transpose(im).convert("RGB")]
    pages = []
    for i in range(getattr(im, "n_frames", 1)):  # multi-page TIFF
        im.seek(i)
        pages.append(ImageOps.exif_transpose(im.copy()).convert("RGB"))
    return pages


def save_page(image: Image.Image) -> str:
    image = image.copy()
    image.thumbnail((MAX_SIDE, MAX_SIDE))
    C.NACHWEISE.mkdir(parents=True, exist_ok=True)
    name = f"{store.new_id()}.jpg"
    image.save(C.NACHWEISE / name, "JPEG", quality=85)
    return name


def store_upload(data: bytes, filename: str) -> list[dict[str, str]]:
    """-> [{"datei": "ab12….jpg", "original": "Scan.pdf", "seite": 1}, …]"""
    return [{"datei": save_page(p), "original": Path(filename).name, "seite": i}
            for i, p in enumerate(load_pages(data, filename), 1)]


def path(name: str) -> Path:
    if not NAME.fullmatch(name):
        raise KeyError(name)
    return C.NACHWEISE / name


def rotate(name: str, degrees: int) -> None:
    """Turn a stored page (90 = clockwise)."""
    p = path(name)
    with Image.open(p) as im:
        turned = im.rotate(-degrees, expand=True)
    turned.save(p, "JPEG", quality=85)


def text_runs_vertically(image: Image.Image) -> bool:
    """True if the lines of text run top to bottom (photo taken sideways). Ink is measured
    against the local background, so the hard shadows of phone photos do not count; text lines
    and table rows give a striped profile across them. Forms have far more rows than columns,
    so only a clear difference counts (margin 40 %)."""
    g = image.convert("L")
    g.thumbnail((1000, 1000))
    ink = ImageChops.subtract(g.filter(ImageFilter.BoxBlur(15)), g).point(lambda v: 255 if v > 25 else 0)
    w, h = ink.size

    def stripes(profile: Image.Image) -> float:
        v = list(profile.getdata())
        return sum(abs(v[i] - v[i - 1]) for i in range(1, len(v))) / max(len(v), 1)
    across_rows, across_cols = stripes(ink.resize((1, h), Image.BOX)), stripes(ink.resize((w, 1), Image.BOX))
    return across_cols > 1.4 * across_rows


def delete(name: str) -> None:
    try:
        path(name).unlink(missing_ok=True)
    except KeyError:
        pass
