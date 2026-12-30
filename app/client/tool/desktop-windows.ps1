param([switch]$Smoke, [switch]$Studio, [switch]$BuildOnly)
$ErrorActionPreference = 'Stop'
Set-Location "$PSScriptRoot/../../.."
$root = (Get-Location).Path
$work = "$root/dist/m3/windows"
$python = "$root/app/backend/.venv/Scripts/python.exe"
$exe = "$work/build/windows/x64/runner/Release/legalai_lab.exe"
& {
    if (-not (Test-Path "$work/windows/runner/main.cpp")) {
        flutter create --platforms windows --project-name legalai_lab --no-pub $work
        if ($LASTEXITCODE) { throw 'flutter create failed' }
    }
    Copy-Item app/client/pubspec.yaml,app/client/pubspec.lock $work -Force
    New-Item -ItemType Directory -Force "$work/assets" | Out-Null
    Copy-Item app/client/assets/*.png "$work/assets/" -Force
    Copy-Item app/client/lib/*.dart "$work/lib/" -Force
    Copy-Item app/desktop/icons/JiXiaobai.ico "$work/windows/runner/resources/app_icon.ico" -Force
    $main = "$work/windows/runner/main.cpp"
    (Get-Content $main -Raw).Replace('L"legalai_lab"', 'L"LegalAIDebate"') | Set-Content $main -Encoding utf8
    # webview_windows 0.4.0 enables legacy coroutines despite requiring C++20.
    # Adjust only this generated target. Don't edit the shared Pub cache.
    $cmake = "$work/windows/CMakeLists.txt"
    $compat = @'

if(MSVC AND TARGET webview_windows_plugin)
  get_target_property(lab_options webview_windows_plugin COMPILE_OPTIONS)
  list(REMOVE_ITEM lab_options "/await")
  set_property(TARGET webview_windows_plugin PROPERTY COMPILE_OPTIONS "${lab_options}")
endif()
'@
    if (!(Select-String -LiteralPath $cmake -SimpleMatch 'get_target_property(lab_options')) {
        Add-Content -LiteralPath $cmake -Value $compat -Encoding utf8
    }
    New-Item -ItemType Directory -Force "$work/tool" | Out-Null
    Copy-Item app/client/tool/desktop_smoke.dart "$work/tool/" -Force
    if ($Studio) {
        New-Item -ItemType Directory -Force dist/m4 | Out-Null
        Copy-Item app/client/tool/studio_smoke.dart "$work/tool/" -Force
    }
    Push-Location $work
    try {
        flutter pub get --enforce-lockfile
        if ($LASTEXITCODE) { throw 'pub get failed' }
        dart analyze lib tool
        if ($LASTEXITCODE) { throw 'Dart analysis failed' }
        flutter build windows --release -t lib/desktop.dart
        if ($LASTEXITCODE) { throw 'Windows build failed' }
        if ($Studio) {
            flutter build windows --release -t tool/studio_smoke.dart
            if ($LASTEXITCODE) { throw 'Studio build failed' }
        } elseif ($Smoke) {
            flutter build windows --release -t tool/desktop_smoke.dart
            if ($LASTEXITCODE) { throw 'Smoke build failed' }
        }
    } finally { Pop-Location }
}
if (!(Test-Path $exe)) { throw 'Release executable missing' }
if ($Studio) {
    & $python tests/frontend_parity/m3.py $exe
    if ($LASTEXITCODE) { throw 'Studio smoke failed' }
    if (!(Select-String -Path dist/m4/interface.log -Pattern '^PASS one live write')) { throw 'Missing final assertion' }
} elseif ($Smoke) {
    & $python tests/frontend_parity/m3.py $exe
    if ($LASTEXITCODE) { throw 'Desktop smoke failed' }
    if (!(Select-String -Path dist/m3/interface.log -Pattern '^PASS one workspace write')) { throw 'Missing final assertion' }
} elseif (!$BuildOnly) {
    $env:LAD_ROOT = $root
    Start-Process -FilePath $exe -WorkingDirectory $root
}
