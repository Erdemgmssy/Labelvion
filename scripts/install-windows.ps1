[CmdletBinding()]
param(
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA 'OpenLabel\app'),
    [string]$DataDir = $(if ($env:OPENLABEL_DATA_DIR) { $env:OPENLABEL_DATA_DIR } else { Join-Path $env:LOCALAPPDATA 'OpenLabel\data' }),
    [switch]$SkipBackup,
    [switch]$CreateShortcut,
    [switch]$SimulateFailureAfterSwap,
    [string]$PauseAtPhase = '',
    [string]$ReadyFile = ''
)

$ErrorActionPreference = 'Stop'
$runningOnWindows = ($PSVersionTable.PSVersion.Major -lt 6) -or $IsWindows
if (-not $runningOnWindows -or $env:PROCESSOR_ARCHITECTURE -ne 'AMD64') {
    throw 'OpenLabel Windows installer requires Windows x64.'
}

$sourceRoot = Split-Path $PSScriptRoot -Parent
$distIndex = Join-Path $sourceRoot 'frontend\dist\index.html'
if (!(Test-Path -LiteralPath $distIndex -PathType Leaf)) {
    throw 'frontend\dist\index.html was not found. Build the frontend first or run from an OpenLabel Windows release package.'
}

$resolvedSource = (Resolve-Path -LiteralPath $sourceRoot).Path.TrimEnd('\')
$targetParent = Split-Path $InstallDir -Parent
if ($targetParent) {
    New-Item -ItemType Directory -Path $targetParent -Force | Out-Null
}
New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null
$resolvedInstall = (Resolve-Path -LiteralPath $InstallDir).Path.TrimEnd('\')

$updateFolders = @('backend\openlabel', 'backend\requirements', 'frontend\dist', 'scripts')
$updateFiles = @(
    'backend\pyproject.toml',
    'OpenLabel.cmd',
    'Stop-OpenLabel.cmd',
    'Install-OpenLabel.cmd',
    'LICENSE',
    'THIRD_PARTY_NOTICES.md',
    'README.md',
    'SECURITY.md',
    'CHANGELOG.md',
    'docs\USAGE.tr.md',
    'docs\AI_GUIDE.md',
    'docs\AI_GUIDE.tr.md',
    'docs\MANUAL_ACCEPTANCE_TEST.tr.md'
)
$allManagedPaths = @($updateFolders) + @($updateFiles)
$statePath = Join-Path $resolvedInstall '.update-state.json'

function Test-PauseHook {
    param([string]$PhaseName)
    if ($PauseAtPhase -and ($PauseAtPhase -eq $PhaseName)) {
        if ($ReadyFile) {
            $rfParent = Split-Path $ReadyFile -Parent
            if ($rfParent) { New-Item -ItemType Directory -Path $rfParent -Force | Out-Null }
            [IO.File]::WriteAllText($ReadyFile, $PhaseName, [Text.UTF8Encoding]::new($false))
        }
        Start-Sleep -Seconds 60
    }
}

function Write-UpdateJournalAtomic {
    param(
        [string]$Path,
        [hashtable]$State
    )
    $tmpPath = "$Path.$([guid]::NewGuid().ToString('N').Substring(0, 8)).tmp"
    $json = $State | ConvertTo-Json -Depth 5
    $bytes = [Text.UTF8Encoding]::new($false).GetBytes($json)
    $fs = $null
    try {
        $fs = New-Object System.IO.FileStream($tmpPath, [System.IO.FileMode]::CreateNew, [System.IO.FileAccess]::Write, [System.IO.FileShare]::None)
        $fs.Write($bytes, 0, $bytes.Length)
        $fs.Flush($true)
    } finally {
        if ($null -ne $fs) { $fs.Dispose() }
    }
    if (Test-Path -LiteralPath $Path -PathType Leaf) {
        [System.IO.File]::Replace($tmpPath, $Path, $null)
    } else {
        Move-Item -LiteralPath $tmpPath -Destination $Path -Force
    }
}

function Move-ItemRelative {
    param(
        [string]$FromRoot,
        [string]$ToRoot,
        [string]$RelativePath
    )
    $src = Join-Path $FromRoot $RelativePath
    $dst = Join-Path $ToRoot $RelativePath
    if (Test-Path -LiteralPath $src) {
        $dstParent = Split-Path $dst -Parent
        New-Item -ItemType Directory -Path $dstParent -Force | Out-Null
        if (Test-Path -LiteralPath $dst) {
            Remove-Item -LiteralPath $dst -Recurse -Force
        }
        Move-Item -LiteralPath $src -Destination $dst -Force
    }
}

function Get-PresentManagedPaths {
    param([string]$RootDir)
    $present = New-Object System.Collections.Generic.List[string]
    foreach ($rel in $allManagedPaths) {
        if (Test-Path -LiteralPath (Join-Path $RootDir $rel)) {
            $present.Add($rel) | Out-Null
        }
    }
    return @($present)
}

function Restore-FromBackupReconciled {
    param(
        [string]$TargetRoot,
        [string]$BackupRoot,
        [string[]]$PlannedPaths,
        [string[]]$HadExistingPaths
    )
    # Always inspect the ACTUAL backup directory contents so recovery works even if killed
    # between moving a path and updating the journal.
    $toRestore = New-Object System.Collections.Generic.HashSet[string]([System.StringComparer]::OrdinalIgnoreCase)
    foreach ($rel in (Get-PresentManagedPaths -RootDir $BackupRoot)) {
        $toRestore.Add($rel) | Out-Null
    }
    foreach ($rel in $HadExistingPaths) {
        if (Test-Path -LiteralPath (Join-Path $BackupRoot $rel)) {
            $toRestore.Add($rel) | Out-Null
        }
    }
    foreach ($rel in $toRestore) {
        $bakPath = Join-Path $BackupRoot $rel
        $livePath = Join-Path $TargetRoot $rel
        if (Test-Path -LiteralPath $bakPath) {
            if (Test-Path -LiteralPath $livePath) {
                Remove-Item -LiteralPath $livePath -Recurse -Force
            }
            $liveParent = Split-Path $livePath -Parent
            New-Item -ItemType Directory -Path $liveParent -Force | Out-Null
            Move-Item -LiteralPath $bakPath -Destination $livePath -Force
        }
    }
    # Remove any newly introduced paths that did NOT exist before the failed update.
    if ($PlannedPaths -and $PlannedPaths.Count -gt 0) {
        $hadSet = New-Object System.Collections.Generic.HashSet[string]([System.StringComparer]::OrdinalIgnoreCase)
        foreach ($h in $HadExistingPaths) { $hadSet.Add($h) | Out-Null }
        foreach ($rel in $PlannedPaths) {
            if (-not $hadSet.Contains($rel)) {
                $newOnly = Join-Path $TargetRoot $rel
                if (Test-Path -LiteralPath $newOnly) {
                    Remove-Item -LiteralPath $newOnly -Recurse -Force
                }
            }
        }
    }
    # Verify every path recorded as pre-existing is now present in TargetRoot before declaring recovery successful.
    foreach ($rel in $HadExistingPaths) {
        if (!(Test-Path -LiteralPath (Join-Path $TargetRoot $rel))) {
            throw "Recovery verification failed: expected pre-existing path is missing: $rel"
        }
    }
}

function Invoke-StartupRecovery {
    param([string]$TargetRoot)
    $journalExists = Test-Path -LiteralPath $statePath -PathType Leaf
    $leftoverBackups = @(Get-ChildItem -LiteralPath $TargetRoot -Force -Directory | Where-Object { $_.Name -like '.update-backup-*' } | Sort-Object LastWriteTime -Descending)
    $leftoverStages = @(Get-ChildItem -LiteralPath $TargetRoot -Force -Directory | Where-Object { $_.Name -like '.update-stage-*' })

    if (-not $journalExists -and $leftoverBackups.Count -eq 0 -and $leftoverStages.Count -eq 0) {
        return
    }

    Write-Output 'Detected interrupted previous update; starting reconciled recovery...'
    $parsed = $null
    if ($journalExists) {
        try {
            $raw = Get-Content -LiteralPath $statePath -Raw -Encoding UTF8
            $parsed = $raw | ConvertFrom-Json
        } catch {
            Write-Warning 'Update journal is corrupt/unreadable; reconciling directly from backup directories.'
            $parsed = $null
        }
    }

    # IMPORTANT: If recovery fails at any point, do NOT delete the journal or backup directories!
    if ($null -ne $parsed -and $parsed.phase -eq 'committed') {
        foreach ($bak in $leftoverBackups) {
            Remove-Item -LiteralPath $bak.FullName -Recurse -Force
        }
        foreach ($stg in $leftoverStages) {
            Remove-Item -LiteralPath $stg.FullName -Recurse -Force
        }
        if ($journalExists) {
            Remove-Item -LiteralPath $statePath -Force
        }
        return
    }

    $backupDir = $null
    if ($null -ne $parsed -and $parsed.backupDir -and (Test-Path -LiteralPath $parsed.backupDir)) {
        $backupDir = $parsed.backupDir
    } elseif ($leftoverBackups.Count -gt 0) {
        $backupDir = $leftoverBackups[0].FullName
    }

    if ($backupDir) {
        $planned = @()
        $hadExisting = @()
        if ($null -ne $parsed) {
            if ($parsed.plannedPaths) { $planned = @($parsed.plannedPaths) }
            if ($parsed.hadExistingPaths) { $hadExisting = @($parsed.hadExistingPaths) }
        }
        Restore-FromBackupReconciled -TargetRoot $TargetRoot -BackupRoot $backupDir -PlannedPaths $planned -HadExistingPaths $hadExisting
        Write-Output "Recovered previous application files from $backupDir."
    }

    # Only clean up temporary directories and journal AFTER reconciliation verified OK.
    foreach ($bak in $leftoverBackups) {
        if (Test-Path -LiteralPath $bak.FullName) {
            Remove-Item -LiteralPath $bak.FullName -Recurse -Force
        }
    }
    foreach ($stg in $leftoverStages) {
        if (Test-Path -LiteralPath $stg.FullName) {
            Remove-Item -LiteralPath $stg.FullName -Recurse -Force
        }
    }
    if ($journalExists) {
        Remove-Item -LiteralPath $statePath -Force
    }
}

# 1. Recover automatically if a previous update was interrupted mid-swap.
Invoke-StartupRecovery -TargetRoot $resolvedInstall

# 2. Stop any running OpenLabel instance in the target directory.
$existingStop = Join-Path $resolvedInstall 'scripts\stop.ps1'
if (Test-Path -LiteralPath $existingStop -PathType Leaf) {
    Write-Output 'Stopping any running OpenLabel instance in the target directory...'
    & $existingStop
}

# 3. Back up existing user data before upgrading.
$existingDb = Join-Path $DataDir 'openlabel.sqlite3'
if (-not $SkipBackup -and (Test-Path -LiteralPath $existingDb -PathType Leaf)) {
    $backupRoot = Join-Path (Split-Path $DataDir -Parent) 'backups'
    $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
    $backupPath = Join-Path $backupRoot "pre-upgrade-$stamp"
    New-Item -ItemType Directory -Path $backupRoot -Force | Out-Null
    Copy-Item -LiteralPath $DataDir -Destination $backupPath -Recurse -Force
    Write-Output "Existing data backed up to $backupPath"
}

# 4. Staged, write-ahead journaled, rollback-safe file update.
$isSeparateInstall = $resolvedSource.ToLowerInvariant() -ne $resolvedInstall.ToLowerInvariant()
$stageDir = $null
$rollbackDir = $null
$plannedPaths = New-Object System.Collections.Generic.List[string]
$hadExistingPaths = New-Object System.Collections.Generic.List[string]

try {
    if ($isSeparateInstall) {
        $stamp = (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + ([guid]::NewGuid().ToString('N').Substring(0, 8))
        $stageDir = Join-Path $resolvedInstall ".update-stage-$stamp"
        $rollbackDir = Join-Path $resolvedInstall ".update-backup-$stamp"
        New-Item -ItemType Directory -Path $stageDir -Force | Out-Null

        Write-Output "Staging OpenLabel files in $stageDir..."
        foreach ($folder in $updateFolders) {
            $src = Join-Path $resolvedSource $folder
            $dst = Join-Path $stageDir $folder
            New-Item -ItemType Directory -Path (Split-Path $dst -Parent) -Force | Out-Null
            Copy-Item -LiteralPath $src -Destination $dst -Recurse -Force
            $plannedPaths.Add($folder) | Out-Null
        }
        foreach ($file in $updateFiles) {
            $srcFile = Join-Path $resolvedSource $file
            if (Test-Path -LiteralPath $srcFile -PathType Leaf) {
                $dstFile = Join-Path $stageDir $file
                New-Item -ItemType Directory -Path (Split-Path $dstFile -Parent) -Force | Out-Null
                Copy-Item -LiteralPath $srcFile -Destination $dstFile -Force
                $plannedPaths.Add($file) | Out-Null
            }
        }

        # Verify critical staged files exist before touching the live installation.
        foreach ($required in @('frontend\dist\index.html', 'scripts\setup-python.ps1', 'backend\openlabel\main.py')) {
            if (!(Test-Path -LiteralPath (Join-Path $stageDir $required) -PathType Leaf)) {
                throw "Staged update is missing required file: $required"
            }
        }

        # Snapshot pre-existing paths BEFORE any move, then persist write-ahead atomic journal!
        foreach ($rel in $plannedPaths) {
            if (Test-Path -LiteralPath (Join-Path $resolvedInstall $rel)) {
                $hadExistingPaths.Add($rel) | Out-Null
            }
        }
        New-Item -ItemType Directory -Path $rollbackDir -Force | Out-Null
        Write-UpdateJournalAtomic -Path $statePath -State @{
            schemaVersion = 2
            phase = 'swapping'
            stageDir = $stageDir
            backupDir = $rollbackDir
            plannedPaths = @($plannedPaths)
            hadExistingPaths = @($hadExistingPaths)
        }

        # Move existing live items into rollback backup.
        $firstBackupMoved = $false
        foreach ($rel in $hadExistingPaths) {
            Move-ItemRelative -FromRoot $resolvedInstall -ToRoot $rollbackDir -RelativePath $rel
            if (-not $firstBackupMoved) {
                $firstBackupMoved = $true
                Test-PauseHook -PhaseName 'after_first_backup_move'
            }
        }

        # Move staged items into live installation.
        Write-Output "Activating staged OpenLabel files in $resolvedInstall..."
        $firstSwapMoved = $false
        foreach ($rel in $plannedPaths) {
            Move-ItemRelative -FromRoot $stageDir -ToRoot $resolvedInstall -RelativePath $rel
            if (-not $firstSwapMoved) {
                $firstSwapMoved = $true
                Test-PauseHook -PhaseName 'after_first_swap_move'
            }
        }
    }

    if ($SimulateFailureAfterSwap) {
        throw 'Simulated update failure after file swap.'
    }

    $toolsSource = Join-Path $resolvedSource '.tools'
    $setupArgs = @{ RuntimeOnly = $true }
    if ((Test-Path -LiteralPath $toolsSource -PathType Container) -and $isSeparateInstall) {
        $setupArgs['ToolsSource'] = $toolsSource
    }
    & (Join-Path $resolvedInstall 'scripts\setup-python.ps1') @setupArgs

    if ($CreateShortcut) {
        $programsDir = [Environment]::GetFolderPath('Programs')
        $shortcutDir = Join-Path $programsDir 'OpenLabel'
        New-Item -ItemType Directory -Path $shortcutDir -Force | Out-Null
        $shell = New-Object -ComObject WScript.Shell
        $launchShortcut = $shell.CreateShortcut((Join-Path $shortcutDir 'OpenLabel.lnk'))
        $launchShortcut.TargetPath = Join-Path $resolvedInstall 'OpenLabel.cmd'
        $launchShortcut.WorkingDirectory = $resolvedInstall
        $launchShortcut.Description = 'Start OpenLabel local dataset annotation platform'
        $launchShortcut.Save()

        $stopShortcut = $shell.CreateShortcut((Join-Path $shortcutDir 'Stop OpenLabel.lnk'))
        $stopShortcut.TargetPath = Join-Path $resolvedInstall 'Stop-OpenLabel.cmd'
        $stopShortcut.WorkingDirectory = $resolvedInstall
        $stopShortcut.Description = 'Stop OpenLabel local service'
        $stopShortcut.Save()
        Write-Output "Start Menu shortcuts created in $shortcutDir"
    }

    # Commit complete: record committed journal atomically BEFORE deleting backup directory.
    if ($isSeparateInstall) {
        Write-UpdateJournalAtomic -Path $statePath -State @{
            schemaVersion = 2
            phase = 'committed'
            stageDir = $stageDir
            backupDir = $rollbackDir
            plannedPaths = @($plannedPaths)
            hadExistingPaths = @($hadExistingPaths)
        }
        Test-PauseHook -PhaseName 'before_commit_cleanup'
        if ($stageDir -and (Test-Path -LiteralPath $stageDir)) {
            Remove-Item -LiteralPath $stageDir -Recurse -Force -ErrorAction SilentlyContinue
        }
        if ($rollbackDir -and (Test-Path -LiteralPath $rollbackDir)) {
            Remove-Item -LiteralPath $rollbackDir -Recurse -Force -ErrorAction SilentlyContinue
        }
        if (Test-Path -LiteralPath $statePath) {
            Remove-Item -LiteralPath $statePath -Force -ErrorAction SilentlyContinue
        }
    }
} catch {
    $originalError = $_
    if ($isSeparateInstall -and $rollbackDir -and (Test-Path -LiteralPath $rollbackDir)) {
        Write-Warning "Update failed ($($originalError.Exception.Message)). Rolling back to previous working version..."
        Restore-FromBackupReconciled -TargetRoot $resolvedInstall -BackupRoot $rollbackDir -PlannedPaths @($plannedPaths) -HadExistingPaths @($hadExistingPaths)
        Remove-Item -LiteralPath $rollbackDir -Recurse -Force
        if ($stageDir -and (Test-Path -LiteralPath $stageDir)) {
            Remove-Item -LiteralPath $stageDir -Recurse -Force -ErrorAction SilentlyContinue
        }
        if (Test-Path -LiteralPath $statePath) {
            Remove-Item -LiteralPath $statePath -Force
        }
    }
    throw $originalError
}

Write-Output "OpenLabel installation complete."
Write-Output "  Application: $resolvedInstall"
Write-Output "  User data:   $DataDir (preserved)"
Write-Output "Double-click OpenLabel.cmd to launch."
