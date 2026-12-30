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

function Stop-InstallerAtPhase {
    param([string]$InstallDir, [string]$DataDir, [string]$PhaseName, [switch]$CheckLock,
        [string]$Installer = (Join-Path $root 'scripts\install-windows.ps1'))
    $readyFile = Join-Path $work ("ready-$PhaseName-" + [guid]::NewGuid().ToString('N') + '.flag')
    $argsList = @(
        '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ('"' + $installer + '"'),
        '-InstallDir', ('"' + $InstallDir + '"'), '-DataDir', ('"' + $DataDir + '"'),
        '-PauseAtPhase', $PhaseName, '-ReadyFile', ('"' + $readyFile + '"')
    )
    $errorLog = "$readyFile.stderr"
    $nativePowerShell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    $modulePath = $env:PSModulePath
    try {
        # A PowerShell 7 parent can otherwise pass its module directories to the 5.1 worker.
        $env:PSModulePath = $null
        $proc = Start-Process -FilePath $nativePowerShell -ArgumentList $argsList -PassThru -WindowStyle Hidden -RedirectStandardError $errorLog
    } finally {
        $env:PSModulePath = $modulePath
    }
    try {
        $deadline = (Get-Date).AddSeconds(20)
        while (-not (Test-Path -LiteralPath $readyFile) -and -not $proc.HasExited -and (Get-Date) -lt $deadline) {
            Start-Sleep -Milliseconds 100
        }
        if (-not (Test-Path -LiteralPath $readyFile) -or $proc.HasExited) {
            $detail = Get-Content -LiteralPath $errorLog -Raw -ErrorAction SilentlyContinue
            throw "Installer did not reach phase $PhaseName in time. $detail"
        }
        if ($CheckLock) {
            $blocked = $false
            try { & $installer -InstallDir $InstallDir -DataDir $DataDir -SimulateFailureAfterSwap }
            catch {
                if ($_.Exception.Message -notlike 'Cannot lock this application installation*') { throw }
                $blocked = $true
            }
            if (-not $blocked) { throw 'Concurrent installer was not blocked.' }
        }
    } finally {
        if (-not $proc.HasExited) { Stop-Process -Id $proc.Id -Force }
        if (-not $proc.WaitForExit(5000)) { throw 'Installer was not terminated.' }
        $proc.Dispose()
    }
}

function Run-RealKillTest {
    param([string]$PhaseName, [string]$Label)
    $installDir = Join-Path $work "inst-$PhaseName"
    $dataDir = Join-Path $work "data-$PhaseName"
    Reset-FakeInstall -InstallDir $installDir -DataDir $dataDir -MarkerText 'V1_ORIGINAL'
    Stop-InstallerAtPhase -InstallDir $installDir -DataDir $dataDir -PhaseName $PhaseName -CheckLock
    $installer = Join-Path $root 'scripts\install-windows.ps1'

    # Next installer invocation (with SimulateFailureAfterSwap so we assert recovery BEFORE new swap commits)
    $failed = $false
    try {
        & $installer -InstallDir $installDir -DataDir $dataDir -SimulateFailureAfterSwap
    } catch {
        if ($_.Exception.Message -ne 'Simulated update failure after file swap.') { throw }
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
    try { & (Join-Path $root 'scripts\install-windows.ps1') -InstallDir $cInst -DataDir $cData -SimulateFailureAfterSwap }
    catch { if ($_.Exception.Message -ne 'Simulated update failure after file swap.') { throw } }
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
    try { & (Join-Path $root 'scripts\install-windows.ps1') -InstallDir $mInst -DataDir $mData -SimulateFailureAfterSwap }
    catch { if ($_.Exception.Message -ne 'Simulated update failure after file swap.') { throw } }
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

    # 6–7. Fail before touching live files if the recorded backup is missing or incomplete.
    foreach ($variant in @('MissingBackupBlocksUpdate', 'IncompleteBackupPreservesIntactFiles')) {
        $inst = Join-Path $work "$variant-install"
        $data = Join-Path $work "$variant-data"
        Reset-FakeInstall -InstallDir $inst -DataDir $data -MarkerText 'LIVE_SENTINEL'
        $bak = Join-Path $inst '.update-backup-audit'
        $backupMarker = Join-Path $bak 'backend\openlabel\marker.txt'
        $liveMarker = Join-Path $inst 'backend\openlabel\marker.txt'
        $db = Join-Path $data 'openlabel.sqlite3'
        $journal = Join-Path $inst '.update-state.json'
        if ($variant -eq 'IncompleteBackupPreservesIntactFiles') {
            New-Item -ItemType Directory -Path (Split-Path $backupMarker -Parent) | Out-Null
            [IO.File]::WriteAllText($backupMarker, 'V1_BACKUP')
            # Make one required original unavailable in both live and backup directories.
            Move-Item -LiteralPath (Join-Path $inst 'frontend\dist') -Destination (Join-Path $work 'held-dist')
        }
        @{
            schemaVersion = 2; phase = 'swapping'; backupDir = $bak; stageDir = (Join-Path $inst '.update-stage-audit')
            plannedPaths = @('backend\openlabel', 'frontend\dist'); hadExistingPaths = @('backend\openlabel', 'frontend\dist')
        } | ConvertTo-Json | Set-Content -LiteralPath $journal -Encoding UTF8
        $originalJournal = (Get-FileHash -LiteralPath $journal).Hash
        $originalData = (Get-FileHash -LiteralPath $db).Hash
        for ($attempt = 1; $attempt -le 2; $attempt++) {
            $failed = $false
            try { & (Join-Path $root 'scripts\install-windows.ps1') -InstallDir $inst -DataDir $data -SimulateFailureAfterSwap }
            catch {
                if ($_.Exception.Message -notlike 'Recovery verification failed:*') { throw }
                $failed = $true
            }
            if (!$failed -or (Get-FileHash -LiteralPath $journal).Hash -ne $originalJournal -or
                (Get-FileHash -LiteralPath $db).Hash -ne $originalData -or [IO.File]::ReadAllText($liveMarker) -ne 'LIVE_SENTINEL' -or
                @(Get-ChildItem -LiteralPath $inst -Filter '.update-stage-*').Count -gt 0) {
                throw "$variant changed the original journal, application, or data."
            }
        }
        if ($variant -eq 'IncompleteBackupPreservesIntactFiles' -and [IO.File]::ReadAllText($backupMarker) -ne 'V1_BACKUP') {
            throw 'Preflight consumed the intact backup file.'
        }
        Write-Output "PASS: $variant"
    }

    # 8. Recover from the durable plan after losing the primary journal, even if rollback itself is killed.
    $inst = Join-Path $work 'Uygulama Alanı'
    $data = Join-Path $work 'Sentetik Veri'
    Reset-FakeInstall -InstallDir $inst -DataDir $data -MarkerText 'V1_ORIGINAL'
    Stop-InstallerAtPhase -InstallDir $inst -DataDir $data -PhaseName 'after_first_swap_move'
    $journal = Join-Path $inst '.update-state.json'
    $backup = (Get-Content -LiteralPath $journal -Raw -Encoding UTF8 | ConvertFrom-Json).backupDir
    $oldFile = Join-Path $backup 'backend\openlabel\marker.txt'
    $held = Join-Path $work 'held-marker.txt'
    Move-Item -LiteralPath $oldFile -Destination $held
    Remove-Item -LiteralPath $journal -Force
    $failed = $false
    try { & (Join-Path $root 'scripts\install-windows.ps1') -InstallDir $inst -DataDir $data -SimulateFailureAfterSwap }
    catch {
        if ($_.Exception.Message -notlike 'Recovery verification failed: backup content is incomplete*') { throw }
        $failed = $true
    }
    if (!$failed -or !(Test-Path -LiteralPath (Join-Path $backup '.recovery-plan.json'))) { throw 'Missing application file was not detected.' }
    Move-Item -LiteralPath $held -Destination $oldFile
    Stop-InstallerAtPhase -InstallDir $inst -DataDir $data -PhaseName 'after_first_restore_move'
    if ([IO.File]::ReadAllText($oldFile) -ne 'V1_ORIGINAL') { throw 'Interrupted rollback consumed the original backup.' }
    try { & (Join-Path $root 'scripts\install-windows.ps1') -InstallDir $inst -DataDir $data -SimulateFailureAfterSwap }
    catch { if ($_.Exception.Message -ne 'Simulated update failure after file swap.') { throw } }
    if ([IO.File]::ReadAllText((Join-Path $inst 'backend\openlabel\marker.txt')) -ne 'V1_ORIGINAL' -or
        [IO.File]::ReadAllText((Join-Path $inst 'frontend\dist\index.html')) -ne '<html>v1</html>' -or
        [IO.File]::ReadAllText((Join-Path $data 'openlabel.sqlite3')) -ne 'USER_DATA_KEEP' -or
        @(Get-ChildItem -LiteralPath $inst -Force -Filter '.update-*').Count -gt 0) {
        throw 'Repeated recovery did not restore the previous application and data.'
    }
    Write-Output 'PASS: MissingPrimaryJournalAndInterruptedRollback'

    # 9. A durable commit survives a process kill before cleanup. Use a synthetic source with no downloads.
    $fixture = Join-Path $work 'package-fixture'
    $inst = Join-Path $work 'commit-install'
    $data = Join-Path $work 'commit-data'
    Reset-FakeInstall -InstallDir $inst -DataDir $data -MarkerText 'V1_ORIGINAL'
    foreach ($path in @('backend\openlabel', 'backend\requirements', 'frontend\dist', 'scripts')) {
        New-Item -ItemType Directory -Path (Join-Path $fixture $path) -Force | Out-Null
    }
    $installer = Join-Path $fixture 'scripts\install-windows.ps1'
    Copy-Item -LiteralPath (Join-Path $root 'scripts\install-windows.ps1') -Destination $installer
    Set-Content -LiteralPath (Join-Path $fixture 'scripts\setup-python.ps1') -Value 'param([switch]$RuntimeOnly)' -Encoding UTF8
    Set-Content -LiteralPath (Join-Path $fixture 'backend\openlabel\main.py') -Value '# Synthetic application' -Encoding UTF8
    [IO.File]::WriteAllText((Join-Path $fixture 'frontend\dist\index.html'), '<html>v2</html>')
    Stop-InstallerAtPhase -Installer $installer -InstallDir $inst -DataDir $data -PhaseName 'before_commit_cleanup'
    $journal = Join-Path $inst '.update-state.json'
    $saved = Get-Content -LiteralPath $journal -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($saved.phase -ne 'committed' -or !(Test-Path -LiteralPath $saved.backupDir)) { throw 'Expected durable commit with backup before cleanup.' }
    & (Join-Path $inst 'scripts\install-windows.ps1') -InstallDir $inst -DataDir $data -SkipBackup
    if ([IO.File]::ReadAllText((Join-Path $inst 'frontend\dist\index.html')) -ne '<html>v2</html>' -or
        [IO.File]::ReadAllText((Join-Path $data 'openlabel.sqlite3')) -ne 'USER_DATA_KEEP' -or
        @(Get-ChildItem -LiteralPath $inst -Force -Filter '.update-*').Count -gt 0) {
        throw 'Committed update did not survive restart and cleanup.'
    }
    Write-Output 'PASS: DurableCommitAfterProcessKill'

    Write-Output 'ALL_WINDOWS_RECOVERY_TESTS_PASSED=true'
} finally {
    Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
}
