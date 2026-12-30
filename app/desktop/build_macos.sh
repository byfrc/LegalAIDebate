#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../.."
test "$(uname -sm)" = "Darwin arm64" || { echo "需要 Apple Silicon Mac" >&2; exit 1; }
build="$PWD/dist/desktop-build"
release="$PWD/dist/macos"
version=1.6.0
mkdir -p "$build" "$release"
[[ -x "$build/venv/bin/python" ]] || python3.11 -m venv "$build/venv"
python="$build/venv/bin/python"
"$python" -m pip --disable-pip-version-check install -r app/backend/requirements.txt -r app/desktop/requirements-macos.lock
stage="$(mktemp -d "$build/stage.XXXXXX")"
trap 'rm -rf "$stage"' EXIT
"$python" -m PyInstaller --noconfirm --distpath "$stage/frozen" --workpath "$build/freeze-work" app/desktop/backend.spec
mkdir "$stage/image"
bundle="$stage/image/LegalAIDebate.app"
mv "$stage/frozen/LegalAIDebate.app" "$bundle"
bash app/client/tool/desktop-macos.sh --build-only
ui="$PWD/dist/m3/LegalAIDebate-Preview.app/Contents"
cp "$ui/MacOS/Preview" "$bundle/Contents/MacOS/DebateWindow"
for framework in FlutterMacOS App; do
  ditto "$ui/Frameworks/$framework.framework" "$bundle/Contents/Frameworks/$framework.framework"
done
plist="$bundle/Contents/Info.plist"
/usr/libexec/PlistBuddy -c "Set :CFBundleExecutable DebateWindow" "$plist"
/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString $version" "$plist"
/usr/libexec/PlistBuddy -c "Add :CFBundleVersion string 147" "$plist"
/usr/libexec/PlistBuddy -c "Delete :LSBackgroundOnly" "$plist"
/usr/libexec/PlistBuddy -c "Add :LSMinimumSystemVersion string 13.0" "$plist"
/usr/libexec/PlistBuddy -c "Add :NSHighResolutionCapable bool true" "$plist"
frontend="$bundle/Contents/Resources/app/frontend"
mkdir -p "$frontend/vendor/katex/fonts" "$frontend/vendor/katex/contrib" "$frontend/examples"
cp app/frontend/{index.html,app.js,personal.js,keys.js,model_reference.json,agent-share.js,styles.css,gemma4-logo.png,workspace_markdown_runtime.js} "$frontend/"
cp -R app/frontend/workspace "$frontend/"
cp -R app/workspace_runtime "$bundle/Contents/Resources/app/"
cp app/frontend/examples/{debate-compare,debate-judge}.json "$frontend/examples/"
cp app/frontend/vendor/{marked.umd.js,purify.min.js,marked.LICENSE.md,purify.LICENSE} "$frontend/vendor/"
cp app/frontend/vendor/katex/{katex.min.js,katex.min.css,LICENSE} "$frontend/vendor/katex/"
cp app/frontend/vendor/katex/contrib/auto-render.min.js "$frontend/vendor/katex/contrib/"
cp app/frontend/vendor/katex/fonts/LICENSE.txt "$frontend/vendor/katex/fonts/"
cp app/frontend/vendor/katex/fonts/KaTeX_*.{woff2,woff,ttf} "$frontend/vendor/katex/fonts/"
archive="$PWD/dist/release-assets/Ollama-darwin.zip"
mkdir -p "$(dirname "$archive")"
if [[ ! -f "$archive" ]]; then
  curl -fL --retry 3 -o "$archive.partial" https://github.com/ollama/ollama/releases/download/v0.40.17/Ollama-darwin.zip
  mv "$archive.partial" "$archive"
fi
echo "86756dc45f30e1447fc9626f828ab6098c26d8c5cc3620bab689f4cbb5411469  $archive" | shasum -a 256 -c -
cp "$archive" "$bundle/Contents/Resources/Ollama-darwin.zip"
codesign --force --sign - "$bundle/Contents/MacOS/DebateBackend"
codesign --force --deep --sign - "$bundle"
codesign --verify --deep --strict "$bundle"
cp app/desktop/icons/JiXiaobai.icns "$stage/image/.VolumeIcon.icns"
ln -s /Applications "$stage/image/Applications"
name="LegalAIDebate-v$version-arm64.dmg"
hdiutil create -quiet -fs HFS+ -format UDRW -volname "LegalAIDebate $version" -srcfolder "$stage/image" "$stage/writable.dmg"
# Finder reads the custom-icon flag from the root of the mounted volume.
mkdir "$stage/mount"
hdiutil attach -quiet -nobrowse -mountpoint "$stage/mount" "$stage/writable.dmg"
trap 'hdiutil detach -quiet "$stage/mount" && rm -rf "$stage"' EXIT
SetFile -a C "$stage/mount"
hdiutil detach -quiet "$stage/mount"
trap 'rm -rf "$stage"' EXIT
hdiutil convert -quiet "$stage/writable.dmg" -format UDZO -o "$build/$name" -ov
hdiutil verify -quiet "$build/$name"
mv -f "$build/$name" "$release/$name"
shasum -a 256 "$release/$name"
