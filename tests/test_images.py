import io
from pathlib import Path

import pytest
from PIL import Image

from app import images


def jpeg_with_orientation(orientation: int) -> bytes:
    im = Image.new("RGB", (400, 200), "white")  # landscape pixels
    exif = Image.Exif()
    exif[0x0112] = orientation
    buf = io.BytesIO()
    im.save(buf, "JPEG", exif=exif)
    return buf.getvalue()


def test_exif_rotation_applied():
    pages = images.load_pages(jpeg_with_orientation(6), "IMG_0001.JPG")  # 6 = rotate 90° to view
    assert len(pages) == 1 and pages[0].size == (200, 400)


def test_pdf_pages():
    buf = io.BytesIO()
    a = Image.new("RGB", (595, 842), "white")
    a.save(buf, "PDF", save_all=True, append_images=[Image.new("RGB", (595, 842), "white")])
    stored = images.store_upload(buf.getvalue(), "Scan.pdf")
    assert [s["seite"] for s in stored] == [1, 2]
    assert all(images.path(s["datei"]).exists() for s in stored)


def test_heic_from_iphone():
    data = (Path(__file__).parent / "fixtures" / "klein.heic").read_bytes()  # made with macOS sips
    assert images.HEIF
    assert images.load_pages(data, "IMG_1234.HEIC")[0].size == (120, 60)


def test_rotate_and_bad_names():
    name = images.store_upload(jpeg_with_orientation(1), "a.jpg")[0]["datei"]
    images.rotate(name, 90)
    with Image.open(images.path(name)) as im:
        assert im.size == (200, 400)
    with pytest.raises(KeyError):
        images.path("../kartei.json")
    with pytest.raises(images.BadFile):
        images.load_pages(b"hello", "notes.txt")
    with pytest.raises(images.BadFile):
        images.load_pages(b"not an image", "x.jpg")


def test_iphone_mpo_is_one_page_and_tiff_pages():
    buf = io.BytesIO()
    Image.new("RGB", (300, 400), "white").save(buf, "MPO", save_all=True, append_images=[Image.new("RGB", (150, 200), "gray")])
    assert len(images.load_pages(buf.getvalue(), "IMG_2067.jpeg")) == 1
    buf = io.BytesIO()
    Image.new("RGB", (30, 40), "white").save(buf, "TIFF", save_all=True, append_images=[Image.new("RGB", (30, 40), "gray")])
    assert len(images.load_pages(buf.getvalue(), "scan.tif")) == 2
