import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="fahrerkartei-test-"))
os.environ["WORKER"] = "0"
os.environ["RECOGNIZER"] = "none"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402

from app import config as C  # noqa: E402


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "DATA_DIR", tmp_path)
    monkeypatch.setattr(C, "KARTEI", tmp_path / "kartei.json")
    monkeypatch.setattr(C, "NACHWEISE", tmp_path / "nachweise")
    monkeypatch.setattr(C, "SICHERUNG", tmp_path / "sicherung")
    C.ensure_dirs()
    return tmp_path
