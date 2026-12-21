#!/bin/bash
# Cross-package using the Windows x64 runtime, wheels, WebView2 SDK and reference assemblies.
set -euo pipefail
cd "$(dirname "$0")/../../.."
root="$PWD"
src="$root/app/desktop/windows"
work="$root/dist/windows-build"
mkdir -p "$root/dist/release-assets" "$root/dist/windows"
cd "$work"
python3 - "$root" <<'PY'
import sys,shutil,zipfile
from pathlib import Path
root=Path(sys.argv[1])
desktop=root/'app/desktop'
payload=Path('payload')
rt=payload/'runtime'
rt.mkdir(parents=True,exist_ok=True)
with zipfile.ZipFile('cache/python-3.11.9-embed-amd64.zip') as archive:
    archive.extractall(rt)
(rt/'python311._pth').write_text('python311.zip\n.\nLib/site-packages\n../service\nimport site\n')
deps=rt/'Lib/site-packages'
if not list(Path('wheels').glob('quickjs_ng-0.18.0.2-*-win_amd64.whl')):
    sys.exit('缺少工作台离线检查器，请按 python-requirements.lock 准备 quickjs-ng Windows x64 wheel')
for wheel in Path('wheels').glob('*.whl'):
    with zipfile.ZipFile(wheel) as archive:
        for member in archive.infolist():
            if member.is_dir(): continue
            parts=member.filename.split('/')
            if parts[0].endswith('.data'):
                if parts[1] not in {'purelib','platlib'}:continue
                parts=parts[2:]
            path=deps.joinpath(*parts)
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(archive.read(member))
shutil.copy2(next((deps/'numpy.libs').glob('msvcp140-*.dll')),rt/'msvcp140.dll')
service=payload/'service'
for generated in (service,payload/'frontend'):
    if generated.exists():shutil.rmtree(generated)
shutil.copytree(root/'app/backend/app',service/'app',ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
shutil.copy2(root/'app/backend/sqlite_backup.py',service)
for f in ('server.py','model_setup.py','ollama_runtime.py'):
    shutil.copy2(desktop/f,service)
shutil.copy2(desktop/'windows/win_server.py',service)
shutil.copytree(root/'app/frontend',payload/'frontend',ignore=shutil.ignore_patterns('preview','.DS_Store'))
with zipfile.ZipFile('cache/webview.nupkg') as archive:
    for name in ('lib/net462/Microsoft.Web.WebView2.Core.dll','lib/net462/Microsoft.Web.WebView2.WinForms.dll','runtimes/win-x64/native/WebView2Loader.dll'):
        (payload/Path(name).name).write_bytes(archive.read(name))
    for name in ('LICENSE.txt','NOTICE.txt'):
        (payload/('WebView2-'+name)).write_bytes(archive.read(name))
shutil.copy2('cache/webview-bootstrap.exe',payload/'MicrosoftEdgeWebview2Setup.exe')
PY
refs=()
for lib in refs/*.dll payload/Microsoft.Web.WebView2.*.dll; do refs+=("-reference:$lib"); done
compilers=(tools/dotnet/sdk/*/Roslyn/bincore/csc.dll)
tools/dotnet/dotnet "${compilers[0]}" -nologo -noconfig -nostdlib+ -target:winexe -platform:x64 -optimize+ "-win32manifest:$src/host.manifest" "-win32icon:$src/../icons/JiXiaobai.ico" -out:payload/LegalAIDebate.exe "${refs[@]}" "$src/Host.cs"
asset="$root/dist/release-assets/OllamaSetup.exe"
if [[ ! -f "$asset" ]]; then
  curl -fL --retry 3 -o "$asset.partial" https://github.com/ollama/ollama/releases/download/v0.40.17/OllamaSetup.exe
  mv "$asset.partial" "$asset"
fi
echo "2eeb9ff7ef83902b5d48562dbaf0af5489829c3d52435fb8067ddad23cb33c65  $asset" | shasum -a 256 -c -
cert="$work/cache/DigiCertCSECCP384RootG5.crt"
if [[ ! -f "$cert" ]]; then
  curl -fsSL --retry 3 -o "$cert" https://cacerts.digicert.com/DigiCertCSECCP384RootG5.crt
fi
cat /etc/ssl/cert.pem > "$work/cache/code-signing-roots.pem"
openssl x509 -inform DER -in "$cert" >> "$work/cache/code-signing-roots.pem"
osslsigncode verify -CAfile "$work/cache/code-signing-roots.pem" -in "$asset" > "$work/cache/ollama-signature.log"
# Publish a complete installer atomically, including same-version repair builds.
out="$root/dist/windows/LegalAIDebate-v1.5.1-windows-x64-setup.exe"
makensis -V2 "-DOUTPUT_FILE=$out.partial" -NOCD "$src/installer.nsi"
mv -f "$out.partial" "$out"
