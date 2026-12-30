#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../../.."
root="$PWD"
export FLUTTER_SUPPRESS_ANALYTICS=true
export FLUTTER_ROOT="${FLUTTER_ROOT:-$root/dist/m1/flutter}"
export PATH="$FLUTTER_ROOT/bin:$PATH"
out="$root/dist/m3/LegalAIDebate-Preview.app/Contents"
entry=lib/desktop.dart
if [[ "${1:-}" == "--smoke" ]]; then
  out="$root/dist/m3/Smoke.app/Contents"
  entry=tool/desktop_smoke.dart
elif [[ "${1:-}" == "--studio" ]]; then
  mkdir -p "$root/dist/m3"
  out="$root/dist/m4/StudioTest.app/Contents"
  entry=tool/studio_smoke.dart
elif [[ "${1:-}" == "--exercise" ]]; then
  out="$root/dist/m3/Exercise.app/Contents"
  entry=tool/desktop_exercise.dart
fi
mkdir -p "$out"/{Frameworks,MacOS,Resources}
cd app/client
flutter pub get --enforce-lockfile
flutter assemble --output="$out/Frameworks" -dTargetPlatform=darwin -dTargetFile="$entry" \
  -dBuildMode=release -dDarwinArchs=arm64 -dTreeShakeIcons=false release_macos_bundle_flutter_assets
plugins=()
if [[ "${1:-}" == "--studio" ]]; then
  plugins+=("-D" "STUDIO_FIXTURES")
fi
for name in desktop_drop pasteboard; do
  path=$("$root/app/backend/.venv/bin/python" -c 'import json,sys,urllib.parse;print(urllib.parse.unquote(urllib.parse.urlparse(next(p["rootUri"] for p in json.load(open(".dart_tool/package_config.json"))["packages"] if p["name"]==sys.argv[1])).path))' "$name")
  plugins+=("$path"/macos/*/Sources/*/*.swift)
done
swiftc -target arm64-apple-macos13.0 -F "$out/Frameworks" -framework FlutterMacOS \
  -Xlinker -rpath -Xlinker @executable_path/../Frameworks macos/Desktop.swift "${plugins[@]}" -o "$out/MacOS/Preview"
cat > "$out/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>local.legalai.FlutterPreview</string>
<key>CFBundleExecutable</key><string>Preview</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleName</key><string>LegalAI Preview</string>
<key>CFBundleVersion</key><string>1</string>
<key>CFBundleShortVersionString</key><string>0.1.0</string>
<key>NSHighResolutionCapable</key><true/>
<key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
</dict></plist>
PLIST
codesign -s - --force --deep "$out/.."
cd "$root"
if [[ "${1:-}" == "--smoke" || "${1:-}" == "--studio" || "${1:-}" == "--exercise" ]]; then
  exec app/backend/.venv/bin/python tests/frontend_parity/m3.py "$out/MacOS/Preview"
fi
if [[ "${1:-}" != "--build-only" ]]; then exec "$out/MacOS/Preview"; fi
