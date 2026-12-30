# Permanent Windows Update Rollback & Real Process-Kill Recovery Regression Tests
# Invoked with: powershell.exe -NoProfile -ExecutionPolicy Bypass -File tests\test_windows_update_recovery.ps1
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$work = Join-Path ([IO.Path]::GetTempPath()) ("openlabel-win-recovery-" + [guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Path $work -Force | Out-Null

function Reset-FakeInstall {
    param([string]$InstallDir, [string]$DataDir, [string]$MarkerText)
    if (Test-Path -LiteralPath $InstallDir) { Remove-Item -LiteralPath $InstallDir -Recurse -Force }
    if (Test-Path -LiteralPath $DataDir) { Remove-Item -LiteralPath $DataDir -Recurse -Force }
    New-Item -ItemType Directory -Path (Join-Path $InstallDir 'backend\openlabel') -Force | Out-Null
    New-Item -ItemType Directory -Path (Join-Path $InstallDir 'frontend\dist') -Force | Out-Null
    New-Item -ItemType Directory -Path (Join-Path $InstallDir 'scripts') -Force | Out-Null
    New-Item -ItemType Directory -Path $DataDir -Force | Out-Null
    [IO.File]::WriteAllText((Join-Path $InstallDir 'backend\openlabel\marker.txt'), $MarkerText, [Text.UTF8Encoding]::new($false))
    [IO.File]::WriteAllText((Join-Path $InstallDir 'frontend\dist\index.html'), '<html>v1</html>', [Text.UTF8Encoding]::new($false))
    [IO.File]::WriteAllText((Join-Path $DataDir 'openlabel.sqlite3'), 'USER_DATA_KEEP', [Text.UTF8Encoding]::new($false))
}

function Run-RealKillTest {
    param([string]$PhaseName, [string]$Label)
    $installDir = Join-Path $work "inst-$PhaseName"
    $dataDir = Join-Path $work "data-$PhaseName"
    $readyFile = Join-Path $work "ready-$PhaseName.flag"
    Reset-FakeInstall -InstallDir $installDir -DataDir $dataDir -MarkerText 'V1_ORIGINAL'

    $installer = Join-Path $root 'scripts\install-windows.ps1'
    $argsList = @(
        '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $installer,
        '-InstallDir', $installDir, '-DataDir', $dataDir,
        '-PauseAtPhase', $PhaseName, '-ReadyFile', $readyFile
    )
    $proc = Start-Process -FilePath 'powershell.exe' -ArgumentList $argsList -PassThru -WindowStyle Hidden
    $deadline = (Get-Date).AddSeconds(20)
    while (-not (Test-Path -LiteralPath $readyFile) -and (Get-Date) -lt $deadline) {
        Start-Sleep -Milliseconds 100
    }
    if (-not (Test-Path -LiteralPath $readyFile)) {
        if (-not $proc.HasExited) { Stop-Process -Id $proc.Id -Force }
        throw "$Label did not reach phase $PhaseName in time."
    }

    # REAL hard process termination!
    Stop-Process -Id $proc.Id -Force
    $proc.WaitForExit(5000) | Out-Null

    # Next installer invocation (with SimulateFailureAfterSwap so we assert recovery BEFORE new swap commits)
    $failed = $false
    try {
        & $installer -InstallDir $installDir -DataDir $dataDir -SimulateFailureAfterSwap
    } catch {
        $failed = $true
    }
    if (-not $failed) { throw "$Label expected simulated failure hook after recovery." }

    $marker = [IO.File]::ReadAllText((Join-Path $installDir 'backend\openlabel\marker.txt'), [Text.UTF8Encoding]::new($false))
    $html = [IO.File]::ReadAllText((Join-Path $installDir 'frontend\dist\index.html'), [Text.UTF8Encoding]::new($false))
    $db = [IO.File]::ReadAllText((Join-Path $dataDir 'openlabel.sqlite3'), [Text.UTF8Encoding]::new($false))
    if ($marker -ne 'V1_ORIGINAL') { throw "$Label failed! marker=$marker" }
    if ($html -ne '<html>v1</html>') { throw "$Label failed! html=$html" }
    if ($db -ne 'USER_DATA_KEEP') { throw "$Label altered user data!" }
    if (Test-Path -LiteralPath (Join-Path $installDir '.update-state.json')) { throw "$Label leaked .update-state.json" }
    $leftovers = @(Get-ChildItem -LiteralPath $installDir -Force | Where-Object { $_.Name -like '.update-*' })
    if ($leftovers.Count -ne 0) { throw "$Label leaked temp dirs: $($leftovers.Name -join ', ')" }
    Write-Output "PASS: $Label (real Stop-Process -Force at $PhaseName)"
}

try {
    # 1. Real kill immediately after moving first live folder into backup
    Run-RealKillTest -PhaseName 'after_first_backup_move' -Label 'RealKillAfterFirstBackupMove'

    # 2. Real kill immediately after moving first staged folder into live dir
    Run-RealKillTest -PhaseName 'after_first_swap_move' -Label 'RealKillAfterFirstSwapMove'

    # 3. Torn / corrupt .update-state.json recovery reconciled from actual backup directory
    $cInst = Join-Path $work 'inst-corrupt'
    $cData = Join-Path $work 'data-corrupt'
    Reset-FakeInstall -InstallDir $cInst -DataDir $cData -MarkerText 'BROKEN_V2'
    $cBak = Join-Path $cInst '.update-backup-torn'
    New-Item -ItemType Directory -Path (Join-Path $cBak 'backend\openlabel') -Force | Out-Null
    [IO.File]::WriteAllText((Join-Path $cBak 'backend\openlabel\marker.txt'), 'SAFE_V1_TORN', [Text.UTF8Encoding]::new($false))
    [IO.File]::WriteAllText((Join-Path $cInst '.update-state.json'), '{"schemaVersion":2,"phase":"swapp', [Text.UTF8Encoding]::new($false))
    try { & (Join-Path $root 'scripts\install-windows.ps1') -InstallDir $cInst -DataDir $cData -SimulateFailureAfterSwap } catch {}
    $m3 = [IO.File]::ReadAllText((Join-Path $cInst 'backend\openlabel\marker.txt'), [Text.UTF8Encoding]::new($false))
    if ($m3 -ne 'SAFE_V1_TORN') { throw "Corrupt journal recovery failed! marker=$m3" }
    Write-Output 'PASS: CorruptTornJournalRecovery'

    # 4. Missing .update-state.json with leftover .update-backup-* directory
    $mInst = Join-Path $work 'inst-missing'
    $mData = Join-Path $work 'data-missing'
    Reset-FakeInstall -InstallDir $mInst -DataDir $mData -MarkerText 'BROKEN_V2_NO_JSON'
    $mBak = Join-Path $mInst '.update-backup-orphan'
    New-Item -ItemType Directory -Path (Join-Path $mBak 'backend\openlabel') -Force | Out-Null
    [IO.File]::WriteAllText((Join-Path $mBak 'backend\openlabel\marker.txt'), 'SAFE_V1_ORPHAN', [Text.UTF8Encoding]::new($false))
    try { & (Join-Path $root 'scripts\install-windows.ps1') -InstallDir $mInst -DataDir $mData -SimulateFailureAfterSwap } catch {}
    $m4 = [IO.File]::ReadAllText((Join-Path $mInst 'backend\openlabel\marker.txt'), [Text.UTF8Encoding]::new($false))
    if ($m4 -ne 'SAFE_V1_ORPHAN') { throw "Missing journal recovery failed! marker=$m4" }
    Write-Output 'PASS: MissingJournalOrphanBackupRecovery'

    # 5. Recovery verification failure MUST preserve .update-state.json AND backup directory!
    $fInst = Join-Path $work 'inst-fail-preserve'
    $fData = Join-Path $work 'data-fail-preserve'
    Reset-FakeInstall -InstallDir $fInst -DataDir $fData -MarkerText 'KEEP_V1'
    Remove-Item -LiteralPath (Join-Path $fInst 'backend\openlabel') -Recurse -Force
    $fBak = Join-Path $fInst '.update-backup-missing-item'
    New-Item -ItemType Directory -Path $fBak -Force | Out-Null
    $fState = @{
        schemaVersion = 2
        phase = 'swapping'
        stageDir = (Join-Path $fInst '.update-stage-missing')
        backupDir = $fBak
        plannedPaths = @('backend\openlabel')
        hadExistingPaths = @('backend\openlabel')
    } | ConvertTo-Json
    [IO.File]::WriteAllText((Join-Path $fInst '.update-state.json'), $fState, [Text.UTF8Encoding]::new($false))
    $threwPreserve = $false
    try {
        & (Join-Path $root 'scripts\install-windows.ps1') -InstallDir $fInst -DataDir $fData
    } catch {
        $threwPreserve = $true
    }
    if (-not $threwPreserve) { throw 'Expected recovery verification failure when pre-existing path missing from backup.' }
    if (!(Test-Path -LiteralPath (Join-Path $fInst '.update-state.json'))) { throw 'Journal was deleted after failed recovery!' }
    if (!(Test-Path -LiteralPath $fBak)) { throw 'Backup directory was deleted after failed recovery!' }
    Write-Output 'PASS: FailedRecoveryPreservesJournalAndBackup'

    Write-Output 'ALL_WINDOWS_RECOVERY_TESTS_PASSED=true'
} finally {
    Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
}
