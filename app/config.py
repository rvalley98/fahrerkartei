"""Settings from environment variables - the desktop launcher (desktop/launcher.py) sets them."""

from __future__ import annotations

import os
from pathlib import Path

DATA_DIR = Path(os.environ.get("DATA_DIR") or Path.home() / "Documents" / "Fahrerkartei")

try:  # repo root (development) or the bundle's resources (Mac/Windows app)
    VERSION = (Path(__file__).resolve().parent.parent / "VERSION").read_text("utf-8").strip()
except OSError:
    VERSION = "dev"

KARTEI = DATA_DIR / "kartei.json"       # drivers, vehicles, Termine, settings
NACHWEISE = DATA_DIR / "nachweise"      # photos/scans of the protocols (JPEG, one file per page)
SICHERUNG = DATA_DIR / "sicherung"      # last versions of kartei.json

# Recognition of names on the protocols: "ollama" or "none" (manual ticking only)
RECOGNIZER = os.environ.get("RECOGNIZER", "ollama")
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen2.5vl:7b")
# set by the desktop launcher: "mitgeliefert" (bundled Ollama), "extern" (the user's own) or "fehlt"
OLLAMA_SOURCE = os.environ.get("FAHRERKARTEI_OLLAMA", "")
OLLAMA_TIMEOUT = float(os.environ.get("OLLAMA_TIMEOUT", "1800"))  # CPU inference takes minutes

SCAN_DPI = int(os.environ.get("SCAN_DPI", "200"))
UPLOAD_SUFFIXES = {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".heic", ".heif", ".webp"}

COFFEE_URL = "https://buymeacoffee.com/rvalley98"


def ensure_dirs() -> None:
    for d in (DATA_DIR, NACHWEISE, SICHERUNG):
        d.mkdir(parents=True, exist_ok=True)
