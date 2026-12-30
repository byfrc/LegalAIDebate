param([switch]$AutoRun, [switch]$SkipBuild, [switch]$BuildOnly)
$ErrorActionPreference = 'Stop'
Set-Location "$PSScriptRoot/../../.."
$root = (Get-Location).Path
$work = "$root/dist/m1/windows"
$python = "$root/app/backend/.venv/Scripts/python.exe"
$exe = "$work/build/windows/x64/runner/Release/legalai_lab.exe"
if (-not $SkipBuild) {
    if (-not (Test-Path "$work/windows/runner/main.cpp")) {
        flutter create --platforms windows --project-name legalai_lab --no-pub $work
        if ($LASTEXITCODE) { throw 'flutter create failed' }
    }
    Copy-Item app/client/pubspec.yaml,app/client/pubspec.lock $work -Force
    New-Item -ItemType Directory -Force "$work/assets" | Out-Null
    Copy-Item app/client/assets/*.png "$work/assets/" -Force
    Copy-Item app/client/lib/*.dart "$work/lib/" -Force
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
    Push-Location $work
    try {
        flutter pub get --enforce-lockfile
        if ($LASTEXITCODE) { throw 'pub get failed' }
        dart analyze lib
        if ($LASTEXITCODE) { throw 'Dart analysis failed' }
        flutter build windows --release
        if ($LASTEXITCODE) { throw 'Windows build failed' }
    } finally { Pop-Location }
    $sdkBin = Split-Path -Parent (Get-Command flutter).Source
    $dart = Join-Path $sdkBin 'cache/dart-sdk/bin/dart.exe'
    if (!(Test-Path $dart)) { throw 'Flutter Dart SDK executable missing' }
    & $python tests/frontend_parity/lab.py $dart app/client/tool/check.dart | Tee-Object dist/m1/bridge.log
    if ($LASTEXITCODE) { throw 'Bridge checks failed' }
}
if (!(Test-Path $exe)) { throw 'Release executable missing' }
if ($BuildOnly) { return }
$env:LAD_AUTO = if ($AutoRun) { '1' } else { '0' }
$env:LAD_STRESS = '0'
if ($AutoRun -and (Test-Path dist/m1/windows.log)) { Remove-Item dist/m1/windows.log }
& $python tests/frontend_parity/lab.py $exe
if ($LASTEXITCODE) { throw 'Workspace check failed' }
if ($AutoRun -and !(Select-String -Path dist/m1/windows.log -Pattern '^PASS stream, preview isolation and live actions:')) {
    throw 'Missing verified action trace'
}
