# PyInstaller spec for Fahrerkartei.app - built by macos/build_app.sh
# ruff: noqa
from pathlib import Path

from PyInstaller.utils.hooks import collect_dynamic_libs, collect_submodules

HERE = Path(SPECPATH)
ROOT = HERE.parent
BUILD = HERE / "build"
VERSION = (ROOT / "VERSION").read_text().strip()

a = Analysis(
    [str(ROOT / "desktop" / "launcher.py")],
    pathex=[str(ROOT)],
    binaries=collect_dynamic_libs("pi_heif"),  # libheif + libde265 (LGPL, as separate dylibs)
    datas=[
        (str(ROOT / "app/templates"), "app/templates"),
        (str(ROOT / "app/vornamen.txt"), "app"),
        (str(BUILD / "menubar.png"), "."),
        (str(BUILD / "menubar@2x.png"), "."),
        (str(ROOT / "VERSION"), "."),
        (str(ROOT / "LICENSE"), "."),
        (str(BUILD / "THIRD_PARTY_LICENSES.txt"), "."),
    ],
    hiddenimports=collect_submodules("app") + collect_submodules("uvicorn") + collect_submodules("pi_heif"),
    excludes=["pytest", "tkinter", "pystray"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="Fahrerkartei", console=False,
          target_arch="arm64", codesign_identity=None)
coll = COLLECT(exe, a.binaries, a.datas, name="Fahrerkartei")
app = BUNDLE(
    coll,
    name="Fahrerkartei.app",
    icon=str(BUILD / "Fahrerkartei.icns"),
    bundle_identifier="de.rvalley.fahrerkartei",
    version=VERSION,
    info_plist={
        "CFBundleDisplayName": "Fahrerkartei",
        "CFBundleShortVersionString": VERSION,
        "CFBundleVersion": VERSION,
        "LSMinimumSystemVersion": "13.0",
        "LSUIElement": True,  # menu bar app, the UI is the browser
        "NSHumanReadableCopyright": "Robin Valley",
        "NSAppleEventsUsageDescription": "Zum Auswählen des Datenordners.",
    },
)
