"""Smoke test of a BUILT app (CI, after PyInstaller): server answers, a phone photo (JPEG with
EXIF rotation) and an iPhone HEIC are uploaded as a protocol and stored upright (Pillow, pi-heif),
a PDF is rendered (PDFium), the overview shows the new driver. With SMOKE_EXPECT_OLLAMA=1 also:
the bundled Ollama server was started and answers (no model is downloaded - that is several GB).

    python desktop/smoke_test.py <data dir> [base url]
"""

from __future__ import annotations

import io
import json
import os
import sys
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent


def get(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=10) as r:
        return r.read()


def post(url: str, fields: dict[str, str], files: list[tuple[str, bytes]] = ()) -> str:
    boundary = uuid.uuid4().hex
    body = io.BytesIO()
    for k, v in fields.items():
        body.write(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    for name, data in files:
        body.write(f'--{boundary}\r\nContent-Disposition: form-data; name="dateien"; filename="{name}"\r\n'
                   f'Content-Type: application/octet-stream\r\n\r\n'.encode() + data + b"\r\n")
    body.write(f"--{boundary}--\r\n".encode())
    req = urllib.request.Request(url, body.getvalue(), {"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.geturl()


def wait(what: str, check, seconds: float) -> object:
    end = time.time() + seconds
    while time.time() < end:
        try:
            result = check()
            if result:
                return result
        except Exception:
            pass
        time.sleep(1)
    raise SystemExit(f"FEHLER: {what} (nach {seconds:.0f} s)")


def photo() -> bytes:
    exif = Image.Exif()
    exif[0x0112] = 6  # taken in portrait, stored landscape
    buf = io.BytesIO()
    Image.new("RGB", (800, 600), "white").save(buf, "JPEG", exif=exif)
    return buf.getvalue()


def pdf() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (1654, 2339), "white").save(buf, "PDF", resolution=200)
    return buf.getvalue()


def main(data: Path, base: str) -> None:
    health = json.loads(wait("Server antwortet nicht", lambda: get(f"{base}/health"), 90))
    print("health:", health)
    assert health["app"] == "fahrerkartei", health
    if os.environ.get("SMOKE_EXPECT_OLLAMA") == "1":
        assert health.get("ollama") == "mitgeliefert", f"mitgeliefertes Ollama nicht gewählt: {health}"
        v = json.loads(wait("mitgeliefertes Ollama antwortet nicht", lambda: get(f"{health['ollama_url']}/api/version"), 60))
        print("Ollama:", v)

    post(f"{base}/fahrer/neu", {"name": "Smoke", "vorname": "Test", "aktiv": "1", "blaulicht": "1", "s_count": "0"})
    heic = (ROOT / "tests" / "fixtures" / "klein.heic").read_bytes()
    url = post(f"{base}/termine/neu", {"art": "fahrer", "datum": "2026-01-15"},
               [("IMG_0001.JPG", photo()), ("IMG_0002.HEIC", heic), ("Scan.pdf", pdf())])
    print("Termin:", url)
    assert "/termin/" in url, url
    kartei = json.loads((data / "kartei.json").read_text("utf-8"))
    files = kartei["termine"][0]["dateien"]
    assert len(files) == 3, f"nicht alle Seiten gespeichert: {files}"
    with Image.open(data / "nachweise" / files[0]["datei"]) as im:
        assert im.size == (600, 800), f"Foto nicht aufgerichtet: {im.size}"
    with Image.open(data / "nachweise" / files[1]["datei"]) as im:
        assert im.size == (120, 60), f"HEIC nicht gelesen: {im.size}"
    page = get(f"{base}/").decode("utf-8")
    assert "Smoke, Test" in page, "Fahrer fehlt in der Übersicht"
    assert health["version"] in page, "Version fehlt auf der Seite"
    assert get(f"{base}/export.xlsx")[:2] == b"PK", "Excel-Export fehlgeschlagen"
    print("OK")


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2] if len(sys.argv) > 2 else "http://127.0.0.1:8766")
