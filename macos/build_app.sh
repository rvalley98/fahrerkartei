#!/bin/bash
# Builds Fahrerkartei.app and Fahrerkartei-<version>.dmg (Apple Silicon, macOS >= 13).
#
#   macos/build_app.sh
#
# Needs: Xcode command line tools and uv (brew install uv).
# The app contains Python, the app code and Ollama (name recognition; the model itself is
# downloaded from the app).
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(dirname "$HERE")"
BUILD="$HERE/build"
DIST="$HERE/dist"
VERSION="$(cat "$ROOT/VERSION")"
PY="$BUILD/venv/bin/python"

if [ ! -x "$PY" ]; then
    # python-build-standalone via uv: runs on macOS >= 11 (Homebrew's Python only on the build machine's macOS)
    uv venv --python 3.12 --python-preference only-managed "$BUILD/venv"
fi
uv pip install --quiet --python "$PY" -r "$ROOT/requirements.txt" pyinstaller rumps
"$PY" "$ROOT/desktop/fetch_ollama.py" mac "$BUILD"

"$PY" "$ROOT/desktop/make_icons.py" "$BUILD"
"$PY" "$ROOT/desktop/collect_licenses.py" "$BUILD/THIRD_PARTY_LICENSES.txt" \
    "Ollama (MIT) und mitgelieferte Bibliotheken=$BUILD/ollama-licenses"

rm -rf "$DIST" "$BUILD/pyinstaller"
"$PY" -m PyInstaller --noconfirm --clean --log-level WARN \
    --distpath "$DIST" --workpath "$BUILD/pyinstaller" "$HERE/Fahrerkartei.spec"
APP="$DIST/Fahrerkartei.app"
# Ollama as shipped (its own binaries find their libraries next to them), not through PyInstaller
cp -R "$BUILD/ollama" "$APP/Contents/Resources/ollama"
rm -f "$APP/Contents/Resources/ollama/.version"

# ad-hoc signature (no Apple Developer ID): required on Apple Silicon, macOS asks once on first start
codesign --force --deep --sign - "$APP"
codesign --verify --deep --strict "$APP"

# every binary must run on the minimum macOS - except Ollama, which needs macOS 14 (the launcher
# only starts it there; on macOS 13 participants are ticked by hand)
MIN_OK=13.0
bad=0
while IFS= read -r f; do
    # read all of otool's output (an early awk exit -> SIGPIPE -> pipefail would end the script)
    v="$(otool -l "$f" 2>/dev/null | awk '/LC_BUILD_VERSION/ {b=1} b && /minos/ && !done {print $2; done=1}' || true)"
    [ -z "$v" ] && continue
    if [ "$(printf '%s\n%s\n' "$v" "$MIN_OK" | sort -V | tail -1)" != "$MIN_OK" ] && [ "$v" != "$MIN_OK" ]; then
        echo "zu neu (macOS $v): $f"; bad=1
    fi
done < <(find "$APP" -type f \( -perm -u+x -o -name "*.dylib" -o -name "*.so" \) -not -path "*/Resources/ollama/*")
[ "$bad" = 0 ] || { echo "Abbruch: Bestandteile laufen erst auf neuerem macOS"; exit 1; }

# disk image: app + Applications link + instructions
STAGE="$BUILD/dmg"
rm -rf "$STAGE" && mkdir -p "$STAGE"
cp -R "$APP" "$STAGE/"
ln -s /Applications "$STAGE/Programme"
cp "$HERE/INSTALLATION.txt" "$STAGE/Bitte lesen – Installation.txt"
cp "$ROOT/LICENSE" "$STAGE/Lizenz.txt"
cp "$BUILD/THIRD_PARTY_LICENSES.txt" "$STAGE/Lizenzen Dritter.txt"
DMG="$DIST/Fahrerkartei-$VERSION.dmg"
hdiutil create -quiet -volname "Fahrerkartei $VERSION" -srcfolder "$STAGE" -ov -format UDZO "$DMG"

du -sh "$APP" "$DMG"
echo "Fertig: $DMG"
