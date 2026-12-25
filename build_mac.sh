#!/bin/bash
# Run with bash on macOS, using a Python 3.12 virtual environment.
set -euo pipefail
cd "$(dirname "$0")"
[[ "$(uname -s)" == Darwin ]] || { echo "Requires macOS"; exit 1; }
out="${1:-$PWD}"
mkdir -p "$out"
out="$(cd "$out" && pwd)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
app="$work/image/Codex Pulse.app"
arch="$(uname -m)"
export PYTHONUTF8=1
mkdir -p "$work/Pulse.iconset"
for n in 16 32 128 256 512; do
  sips -z "$n" "$n" docs/assets/avatar.jpg -s format png --out "$work/Pulse.iconset/icon_${n}x${n}.png" >/dev/null
  sips -z "$((n*2))" "$((n*2))" docs/assets/avatar.jpg -s format png --out "$work/Pulse.iconset/icon_${n}x${n}@2x.png" >/dev/null
done
iconutil -c icns "$work/Pulse.iconset"
python -m PyInstaller --noconfirm --windowed --onedir --name "Codex Pulse" \
  --osx-bundle-identifier com.cheesecatlab.codexpulse --icon "$work/Pulse.icns" \
  --workpath "$work/build" --specpath "$work" --distpath "$work/bundle" \
  --add-data "$PWD/config.example.yaml:." --add-data "$PWD/web/index.html:web" --add-data "$PWD/web/default.jpg:web" \
  --add-data "$PWD/LICENSE:." --collect-all apprise --copy-metadata apscheduler \
  --hidden-import uvicorn.lifespan.on --hidden-import uvicorn.protocols.http.h11_impl \
  --hidden-import uvicorn.loops.asyncio --exclude-module pytest "$PWD/mac_app.py"
mkdir "$work/image"
mv "$work/bundle/Codex Pulse.app" "$app"
plutil -replace LSUIElement -bool YES "$app/Contents/Info.plist"
plutil -replace CFBundleShortVersionString -string 0.2.0 "$app/Contents/Info.plist"
plutil -replace CFBundleVersion -string 200 "$app/Contents/Info.plist"
codesign --force --sign - "$app"
codesign --verify --deep --strict "$app"
# Exercise the actual packaged panel, menu item, service and manual readings in a fresh home.
home="$work/home"
data="$home/Library/Application Support/Codex Pulse"
mkdir -p "$data"
echo "offline: true" > "$data/config.yaml"
HOME="$home" PULSE_TEST_HOME="$home" CODEX_HOME="$home/.codex" CODEX_PULSE_PORT=18765 "$app/Contents/MacOS/Codex Pulse" --smoke-test
test -s "$data/data.db"
ln -s /Applications "$work/image/Applications"
file="$out/Codex-Pulse-0.2.0-beta-macOS-$arch.dmg"
hdiutil create -ov -format UDZO -volname "Codex Pulse" -srcfolder "$work/image" "$file"
hdiutil verify "$file"
(cd "$out" && shasum -a 256 "$(basename "$file")" > "$(basename "$file").sha256")
