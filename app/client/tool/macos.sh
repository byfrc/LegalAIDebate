#!/bin/bash
# Local validation app for Apple Silicon. Flutter assemble + Command Line Tools.
set -euo pipefail
cd "$(dirname "$0")/../../.."
root="$PWD"
export FLUTTER_SUPPRESS_ANALYTICS=true
export FLUTTER_ROOT="${FLUTTER_ROOT:-$root/dist/m1/flutter}"
export PATH="$FLUTTER_ROOT/bin:$PATH"
out="$root/dist/m1/LegalAI-Lab.app/Contents"
if [[ "${LAD_AUDIT:-0}" == 1 || "${LAD_LOCAL:-0}" == 1 || "${LAD_PORTABLE:-0}" == 1 ]]; then out="$root/dist/m12/Audit.app/Contents"; fi
mkdir -p "$out"/{Frameworks,MacOS,Resources}
cd app/client
flutter pub get --enforce-lockfile
flutter assemble --output="$out/Frameworks" -dTargetPlatform=darwin -dTargetFile=lib/main.dart \
  -dBuildMode=release -dDarwinArchs=arm64 -dTreeShakeIcons=false release_macos_bundle_flutter_assets
swiftc -target arm64-apple-macos13.0 -F "$out/Frameworks" -framework FlutterMacOS \
  -Xlinker -rpath -Xlinker @executable_path/../Frameworks macos/main.swift -o "$out/MacOS/Lab"
cat > "$out/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>local.legalai.WorkspaceLab</string>
<key>CFBundleExecutable</key><string>Lab</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleName</key><string>LegalAI Lab</string>
<key>CFBundleVersion</key><string>1</string>
<key>CFBundleShortVersionString</key><string>0.1.0</string>
<key>NSHighResolutionCapable</key><true/>
<key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
</dict></plist>
PLIST
codesign -s - --force --deep "$out/.."
cd "$root"
if [[ "${LAD_RECOVER:-0}" == 1 ]]; then
  [[ "${LAD_PORTABLE:-0}" == 1 ]] || exit 2
  exec app/backend/.venv/bin/python tests/frontend_parity/lab.py "$root/app/backend/.venv/bin/python" tests/frontend_parity/recover.py
fi
exec app/backend/.venv/bin/python tests/frontend_parity/lab.py "$out/MacOS/Lab"
