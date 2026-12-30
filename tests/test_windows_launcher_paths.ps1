$ErrorActionPreference = 'Stop'

$repoRoot = Split-Path $PSScriptRoot -Parent
$tempBase = Join-Path ([IO.Path]::GetTempPath()) ("labelvion-launcher-test-" + [guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Path $tempBase -Force | Out-Null

$prevInstallEnv = $env:LABELVION_INSTALL_DIR
$prevLocalAppData = $env:LOCALAPPDATA
try {
    # 1. Extracted package folder (NO .venv) with Turkish chars and spaces
    $extractedDir = Join-Path $tempBase 'Masaüstü Paket Klasörü'
    $extractedScripts = Join-Path $extractedDir 'scripts'
    New-Item -ItemType Directory -Path $extractedScripts -Force | Out-Null
    Copy-Item -LiteralPath (Join-Path $repoRoot 'scripts\start.ps1') -Destination $extractedScripts -Force
    Copy-Item -LiteralPath (Join-Path $repoRoot 'scripts\stop.ps1') -Destination $extractedScripts -Force
    Copy-Item -LiteralPath (Join-Path $repoRoot 'scripts\process-state.ps1') -Destination $extractedScripts -Force

    # 2. Missing local AND missing installed .venv -> clear actionable message
    $fakeLocalAppData = Join-Path $tempBase 'Boş LocalAppData'
    New-Item -ItemType Directory -Path $fakeLocalAppData -Force | Out-Null
    $env:LABELVION_INSTALL_DIR = ''
    $env:LOCALAPPDATA = $fakeLocalAppData
    $failedMsg = ''
    try {
        & (Join-Path $extractedScripts 'start.ps1') -Production
    } catch {
        $failedMsg = $_.Exception.Message
    }
    if ($failedMsg -notmatch 'Install-Labelvion\.cmd') {
        throw "Expected actionable Install-Labelvion.cmd error, got: $failedMsg"
    }
    Write-Output 'PASS: MissingVenvActionableError'

    # 3. Installed target with .venv (Turkish chars & spaces) -> start.ps1 delegates cleanly
    $installedDir = Join-Path $tempBase 'Kurulu Uygulama Alanı\app'
    $installedScripts = Join-Path $installedDir 'scripts'
    $installedVenv = Join-Path $installedDir '.venv\Scripts'
    New-Item -ItemType Directory -Path $installedScripts -Force | Out-Null
    New-Item -ItemType Directory -Path $installedVenv -Force | Out-Null
    Set-Content -LiteralPath (Join-Path $installedVenv 'python.exe') -Value 'stub' -Encoding ascii
    $markerFile = Join-Path $tempBase 'delegated-start.txt'
    $stopMarker = Join-Path $tempBase 'delegated-stop.txt'
    @"
param([switch]`$Production, [switch]`$OpenBrowser, [string]`$NodeExecutable)
"PROD=`$Production|OPEN=`$OpenBrowser" | Set-Content -LiteralPath '$($markerFile.Replace("'", "''"))' -Encoding utf8
exit 0
"@ | Set-Content -LiteralPath (Join-Path $installedScripts 'start.ps1') -Encoding utf8
    @"
"STOPPED" | Set-Content -LiteralPath '$($stopMarker.Replace("'", "''"))' -Encoding utf8
exit 0
"@ | Set-Content -LiteralPath (Join-Path $installedScripts 'stop.ps1') -Encoding utf8

    $env:LABELVION_INSTALL_DIR = $installedDir
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $extractedScripts 'start.ps1') -Production -OpenBrowser | Out-Null
    if (-not (Test-Path -LiteralPath $markerFile)) {
        throw 'start.ps1 did not delegate to installed target.'
    }
    $marker = Get-Content -LiteralPath $markerFile -Raw
    if ($marker -notmatch 'PROD=True\|OPEN=True') {
        throw "Unexpected delegated start args: $marker"
    }
    Write-Output 'PASS: StartDelegatesToInstalledTargetWithUnicodePath'

    # 4. stop.ps1 delegates cleanly to installed target
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $extractedScripts 'stop.ps1') | Out-Null
    if (-not (Test-Path -LiteralPath $stopMarker)) {
        throw 'stop.ps1 did not delegate to installed target.'
    }
    Write-Output 'PASS: StopDelegatesToInstalledTargetWithUnicodePath'

    # 5. stop.ps1 without LABELVION_INSTALL_DIR refuses to claim stopped when port 8000 is still listening
    $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, 8000)
    $portHeld = $false
    try {
        try {
            $listener.Start()
            $portHeld = $true
        } catch {
            $portHeld = $false
        }
        $env:LABELVION_INSTALL_DIR = ''
        $env:LOCALAPPDATA = $fakeLocalAppData
        $prevEap = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        try {
            $out = powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $extractedScripts 'stop.ps1') 2>&1
            $rc = $LASTEXITCODE
        } finally {
            $ErrorActionPreference = $prevEap
        }
        if ($rc -eq 0) {
            throw "stop.ps1 falsely exited 0 while port 8000 was listening! Output: $out"
        }
        if (($out -join ' ') -notmatch '8000') {
            throw "Expected port 8000 warning from stop.ps1, got: $out"
        }
        Write-Output 'PASS: StopRefusesFalseSuccessWhenPort8000Listening'
    } finally {
        if ($portHeld) { $listener.Stop() }
    }

    # 6. stop.ps1 with no running service reports cleanly without claiming a stopped server from wrong dir
    if ($portHeld) {
        $env:LABELVION_INSTALL_DIR = ''
        $env:LOCALAPPDATA = $fakeLocalAppData
        $prevEap = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        try {
            $idleOut = (powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $extractedScripts 'stop.ps1') 2>&1) -join ' '
            $idleRc = $LASTEXITCODE
        } finally {
            $ErrorActionPreference = $prevEap
        }
        if ($idleRc -ne 0 -or $idleOut -notmatch 'No running Labelvion') {
            throw "Unexpected idle stop output: rc=$idleRc out=$idleOut"
        }
        Write-Output 'PASS: StopIdleReportsNoRunningService'
    } else {
        Write-Output 'SKIP: StopIdleReportsNoRunningService (external process already holds port 8000)'
    }

    Write-Output 'ALL_LAUNCHER_PATH_TESTS_PASSED=true'
} finally {
    $env:LABELVION_INSTALL_DIR = $prevInstallEnv
    $env:LOCALAPPDATA = $prevLocalAppData
    if (Test-Path -LiteralPath $tempBase) {
        Remove-Item -LiteralPath $tempBase -Recurse -Force -ErrorAction SilentlyContinue
    }
}
