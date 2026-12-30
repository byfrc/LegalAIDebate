param([ValidateSet('install','desktop','ollama','uninstall')][string]$Phase)
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_OS -ne 'Windows' -or !$env:RUNNER_TEMP) {
    throw 'Run only on disposable GitHub-hosted Windows machines.'
}
$root = "$env:LOCALAPPDATA\Programs\LegalAIDebate"
$key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\LegalAIDebate'
function Invoke-Setup($Path, $Options) {
    $installer = Start-Process -FilePath $Path -ArgumentList $Options -Wait -PassThru
    if ($installer.ExitCode -ne 0) { throw "$Path failed with $($installer.ExitCode)" }
}
switch ($Phase) {
    install {
        if ((Test-Path $root) -or (Test-Path $key)) { throw 'Expected a clean runner' }
        Invoke-Setup "$env:RUNNER_TEMP\setup.exe" '/S'
        $item = Get-ItemProperty $key
        if ($item.InstallLocation -ne $root -or "v$($item.DisplayVersion)" -ne $env:RELEASE_TAG) { throw 'Unexpected install location or version' }
        $files = @('LegalAIDebate.exe','runtime\python.exe','service\win_server.py','OllamaSetup.exe','Uninstall.exe')
        if (Test-Path "$root\flutter_windows.dll") {
            $files += @('app\frontend\index.html','app\workspace_runtime\host.html','data\app.so','service\case_assets\cases.sqlite','service\case_assets\model.onnx')
            & "$root\runtime\python.exe" -c "from app.case_index import embed; assert embed(['test']).shape == (1,512)"
            if ($LASTEXITCODE) { throw 'Case encoder check failed' }
        } else {
            $files += @('frontend\index.html','WebView2Loader.dll')
        }
        foreach ($file in $files) {
            if (!(Test-Path "$root\$file")) { throw "Missing $file" }
        }
        Remove-Item "$env:RUNNER_TEMP\setup.exe"
    }
    desktop {
        $webview = Get-ChildItem "${env:ProgramFiles(x86)}\Microsoft\EdgeWebView\Application\*\msedgewebview2.exe" -ErrorAction SilentlyContinue
        if (!$webview) { Invoke-Setup "$root\MicrosoftEdgeWebview2Setup.exe" '/silent /install' }
        $app = Start-Process "$root\LegalAIDebate.exe" -PassThru
        try {
            for ($i=0; $i -lt 90; $i++) {
                Start-Sleep 1
                $app.Refresh()
                if ($app.HasExited) { throw 'Desktop exited before WebView2 initialized' }
                $child = Get-CimInstance Win32_Process -Filter "ParentProcessId=$($app.Id) AND Name='python.exe'"
                if ($child -and $app.MainWindowHandle -ne 0 -and $app.Responding) { break }
            }
            if ($i -eq 90) { throw 'No responsive desktop window with embedded backend' }
        } finally {
            if (!$app.HasExited) { Stop-Process -Id $app.Id -Force }
            Start-Sleep 3
        }
    }
    ollama {
        # Match the desktop's subprocess.run. Start-Process -Wait also waits
        # for the tray app and service, which may stay alive after setup.
        $installer = Start-Process "$root\OllamaSetup.exe" -ArgumentList '/SILENT /NORESTART' -PassThru
        if (!$installer.WaitForExit(270000)) { throw 'Ollama installer did not exit' }
        Write-Host "Ollama setup exit code: $($installer.ExitCode)"
        if ($installer.ExitCode -ne 0) { throw 'Ollama setup failed' }
        $cli = "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe"
        if (!(Test-Path $cli)) { throw 'Missing installed Ollama CLI' }
        $env:OLLAMA_HOST = '127.0.0.1:11565'
        $server = Start-Process $cli -ArgumentList 'serve' -PassThru
        try {
            for ($i=0; $i -lt 30; $i++) {
                try {
                    $version = Invoke-RestMethod "http://$env:OLLAMA_HOST/api/version" -TimeoutSec 2 -NoProxy
                    if ($version.version) { Write-Host "Ollama $($version.version)"; break }
                } catch { Start-Sleep 1 }
            }
            if ($i -eq 30) { throw 'Local Ollama did not respond' }
        } finally {
            if (!$server.HasExited) { Stop-Process -Id $server.Id -Force }
        }
    }
    uninstall {
        Invoke-Setup "$root\Uninstall.exe" '/S'
        if ((Test-Path $key) -or (Test-Path $root)) { throw 'Installer left files or registry entry' }
    }
}
"✅ $Phase" >> $env:GITHUB_STEP_SUMMARY
