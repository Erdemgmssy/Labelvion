[CmdletBinding()]
param(
    [string]$InstallDir,
    [string]$DataDir,
    [switch]$SkipBackup,
    [switch]$CreateShortcut,
    [switch]$SimulateFailureAfterSwap,
    [string]$PauseAtPhase = '',
    [string]$ReadyFile = ''
)

$ErrorActionPreference = 'Stop'
$runningOnWindows = ($PSVersionTable.PSVersion.Major -lt 6) -or $IsWindows
if (-not $runningOnWindows -or $env:PROCESSOR_ARCHITECTURE -ne 'AMD64') {
    throw 'Labelvion Windows installer requires Windows x64.'
}

$legacyRoot = Join-Path $env:LOCALAPPDATA 'OpenLabel'
$currentRoot = Join-Path $env:LOCALAPPDATA 'Labelvion'
if (!$InstallDir) {
    $InstallDir = Join-Path $currentRoot 'app'
    $legacyApp = Join-Path $legacyRoot 'app'
    if (!(Test-Path -LiteralPath (Join-Path $InstallDir 'Labelvion.cmd') -PathType Leaf) -and
        (Test-Path -LiteralPath (Join-Path $legacyApp 'OpenLabel.cmd') -PathType Leaf)) {
        $InstallDir = $legacyApp
    }
}
if (!$DataDir) {
    $DataDir = if ($env:LABELVION_DATA_DIR) { $env:LABELVION_DATA_DIR }
        elseif ($env:OPENLABEL_DATA_DIR) { $env:OPENLABEL_DATA_DIR }
        elseif (!(Test-Path -LiteralPath (Join-Path $currentRoot 'data\openlabel.sqlite3') -PathType Leaf) -and
            ((Test-Path -LiteralPath (Join-Path $legacyRoot 'data\openlabel.sqlite3') -PathType Leaf) -or
             (Test-Path -LiteralPath (Join-Path $legacyRoot 'models') -PathType Container))) { Join-Path $legacyRoot 'data' }
        else { Join-Path $currentRoot 'data' }
}

$sourceRoot = Split-Path $PSScriptRoot -Parent
$distIndex = Join-Path $sourceRoot 'frontend\dist\index.html'
if (!(Test-Path -LiteralPath $distIndex -PathType Leaf)) {
    throw 'frontend\dist\index.html was not found. Build the frontend first or run from an Labelvion Windows release package.'
}

$resolvedSource = (Resolve-Path -LiteralPath $sourceRoot).Path.TrimEnd('\')
$targetParent = Split-Path $InstallDir -Parent
if ($targetParent) {
    New-Item -ItemType Directory -Path $targetParent -Force | Out-Null
}
New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null
$resolvedInstall = (Resolve-Path -LiteralPath $InstallDir).Path.TrimEnd('\')
$resolvedData = [IO.Path]::GetFullPath($DataDir).TrimEnd('\')
if ($resolvedData -ieq $resolvedInstall -or $resolvedData.StartsWith("$resolvedInstall\", [StringComparison]::OrdinalIgnoreCase) -or
    $resolvedInstall.StartsWith("$resolvedData\", [StringComparison]::OrdinalIgnoreCase)) {
    throw 'Application and user data must be in separate directories.'
}
for ($parent = Get-Item -LiteralPath $resolvedInstall -Force; $null -ne $parent; $parent = $parent.Parent) {
    if ($parent.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw 'The installation directory cannot traverse a reparse point.'
    }
}
for ($candidate = $resolvedData; $candidate; $candidate = Split-Path $candidate -Parent) {
    if ((Test-Path -LiteralPath $candidate) -and
        ((Get-Item -LiteralPath $candidate -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw 'The user data directory cannot traverse a reparse point.'
    }
}

$updateFolders = @('backend\labelvion', 'backend\requirements', 'frontend\dist', 'scripts')
$updateFiles = @(
    'backend\pyproject.toml',
    'Labelvion.cmd',
    'Stop-Labelvion.cmd',
    'Install-Labelvion.cmd',
    'OpenLabel.cmd',
    'Stop-OpenLabel.cmd',
    'Install-OpenLabel.cmd',
    'LICENSE',
    'THIRD_PARTY_NOTICES.md',
    'README.md',
    'README.tr.md',
    'SECURITY.md',
    'CHANGELOG.md',
    'docs\USAGE.tr.md',
    'docs\AI_GUIDE.md',
    'docs\AI_GUIDE.tr.md',
    'docs\MANUAL_ACCEPTANCE_TEST.tr.md',
    'docs\screenshots\image-editor.png',
    'docs\screenshots\model-manager.png'
)
$allManagedPaths = @($updateFolders) + @($updateFiles) + @('backend\openlabel')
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
    try {
        $fs = New-Object System.IO.FileStream($tmpPath, [System.IO.FileMode]::CreateNew, [System.IO.FileAccess]::Write, [System.IO.FileShare]::None)
        try {
            $fs.Write($bytes, 0, $bytes.Length)
            $fs.Flush($true)
        } finally {
            $fs.Dispose()
        }
        if (Test-Path -LiteralPath $Path -PathType Leaf) {
            [System.IO.File]::Replace($tmpPath, $Path, [NullString]::Value)
        } else {
            Move-Item -LiteralPath $tmpPath -Destination $Path
        }
    } catch {
        Remove-Item -LiteralPath $tmpPath -Force -ErrorAction SilentlyContinue
        throw
    }
}

function Move-ItemRelative {
    param(
        [string]$FromRoot,
        [string]$ToRoot,
        [string]$RelativePath
    )
    $src = Get-SafeUpdatePath -Root $FromRoot -RelativePath $RelativePath
    $dst = Get-SafeUpdatePath -Root $ToRoot -RelativePath $RelativePath
    if (!(Test-Path -LiteralPath $src)) {
        throw "Application path missing during update: $RelativePath"
    }
    $dstParent = Split-Path $dst -Parent
    New-Item -ItemType Directory -Path $dstParent -Force | Out-Null
    if (Test-Path -LiteralPath $dst) { Remove-UpdatePath -Path $dst }
    Move-Item -LiteralPath $src -Destination $dst -Force
}

function Get-PresentManagedPaths {
    param([string]$RootDir)
    $present = New-Object System.Collections.Generic.List[string]
    foreach ($rel in $allManagedPaths) {
        if (Test-Path -LiteralPath (Get-SafeUpdatePath -Root $RootDir -RelativePath $rel)) {
            $present.Add($rel) | Out-Null
        }
    }
    return @($present)
}

function Get-SafeUpdatePath {
    param([string]$Root, [string]$RelativePath)
    $current = $Root
    foreach ($part in ($RelativePath -split '\\')) {
        $current = Join-Path $current $part
        if ((Test-Path -LiteralPath $current) -and
            ((Get-Item -LiteralPath $current -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw 'Update paths cannot traverse a reparse point.'
        }
    }
    return $current
}

function Get-UpdateDirectory {
    param([string]$TargetRoot, [string]$Path, [string]$Kind)
    if (-not $Path) { return $null }
    $name = Split-Path $Path -Leaf
    $expected = Join-Path $TargetRoot $name
    if ($name -notmatch ('^\.update-' + $Kind + '-[a-zA-Z0-9-]+$') -or
        ![string]::Equals($expected, $Path, [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Update journal contains an invalid recovery directory.'
    }
    return Get-SafeUpdatePath -Root $TargetRoot -RelativePath $name
}

function Get-SafeTreeEntries {
    param([string]$Path)
    $pending = New-Object 'System.Collections.Generic.Stack[System.IO.FileSystemInfo]'
    $pending.Push((Get-Item -LiteralPath $Path -Force))
    while ($pending.Count -gt 0) {
        $entry = $pending.Pop()
        if ($entry.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw 'Update paths cannot contain a reparse point.'
        }
        $entry
        if ($entry.PSIsContainer) {
            foreach ($child in (Get-ChildItem -LiteralPath $entry.FullName -Force)) { $pending.Push($child) }
        }
    }
}

function Remove-UpdatePath {
    param([string]$Path)
    $null = Get-SafeTreeEntries -Path $Path
    Remove-Item -LiteralPath $Path -Recurse -Force
}

function Get-PathFingerprint {
    param([string]$Path)
    $item = Get-Item -LiteralPath $Path -Force
    $entries = Get-SafeTreeEntries -Path $Path | Sort-Object FullName
    $records = foreach ($entry in $entries) {
        $relative = $entry.FullName.Substring($item.FullName.Length)
        if ($entry.PSIsContainer) {
            [pscustomobject]@{ path = $relative; type = 'directory' }
        } else {
            [pscustomobject]@{ path = $relative; type = 'file'; sha256 = (Get-FileHash -LiteralPath $entry.FullName).Hash }
        }
    }
    $json = ConvertTo-Json -InputObject @($records) -Depth 3 -Compress
    $hasher = [Security.Cryptography.SHA256]::Create()
    try { return [BitConverter]::ToString($hasher.ComputeHash([Text.Encoding]::UTF8.GetBytes($json))) }
    finally { $hasher.Dispose() }
}

function Restore-FromBackupReconciled {
    param([string]$TargetRoot, [string]$BackupRoot, [string]$StageRoot, $Plan)
    if (!$BackupRoot -or !(Test-Path -LiteralPath $BackupRoot -PathType Container)) {
        throw 'Recovery verification failed: the application backup directory is missing.'
    }

    $restore = @{}
    $verified = @{}
    $oldPaths = @($Plan.hadExistingPaths)
    # Check the entire rollback before modifying any live path.
    foreach ($rel in $oldPaths) {
        $livePath = Get-SafeUpdatePath -Root $TargetRoot -RelativePath $rel
        $backupPath = Get-SafeUpdatePath -Root $BackupRoot -RelativePath $rel
        $fingerprint = if ($Plan.schemaVersion -eq 3) { $Plan.previousFingerprints.$rel } else { $null }
        if ($Plan.schemaVersion -eq 3 -and -not $fingerprint) {
            throw 'Recovery verification failed: an original path fingerprint is missing.'
        }
        if (Test-Path -LiteralPath $backupPath) {
            $actual = Get-PathFingerprint -Path $backupPath
            if ($fingerprint -and $actual -cne $fingerprint) {
                throw "Recovery verification failed: backup content is incomplete: $rel"
            }
            $restore[$rel] = $backupPath
            $verified[$rel] = $actual
            continue
        }
        # An unprocessed original may still be live. Legacy journals have no original hash.
        $untouched = if ($fingerprint) {
            (Test-Path -LiteralPath $livePath) -and ((Get-PathFingerprint -Path $livePath) -ceq $fingerprint)
        } else {
            $StageRoot -and (Test-Path -LiteralPath (Get-SafeUpdatePath -Root $StageRoot -RelativePath $rel)) -and
                (Test-Path -LiteralPath $livePath)
        }
        if (-not $untouched) {
            throw "Recovery verification failed: original path missing from the backup: $rel"
        }
        $verified[$rel] = Get-PathFingerprint -Path $livePath
    }

    $scratch = Get-SafeUpdatePath -Root $BackupRoot -RelativePath '.restore'
    $firstRestored = $false
    foreach ($rel in $oldPaths) {
        if (-not $restore.ContainsKey($rel)) { continue }
        if (Test-Path -LiteralPath $scratch) { Remove-UpdatePath -Path $scratch }
        New-Item -ItemType Directory -Path $scratch | Out-Null
        $copy = Join-Path $scratch $rel
        New-Item -ItemType Directory -Path (Split-Path $copy -Parent) -Force | Out-Null
        Copy-Item -LiteralPath $restore[$rel] -Destination $copy -Recurse -Force
        if ((Get-PathFingerprint -Path $copy) -cne $verified[$rel]) {
            throw "Recovery verification failed: restored copy does not match: $rel"
        }
        Move-ItemRelative -FromRoot $scratch -ToRoot $TargetRoot -RelativePath $rel
        if (-not $firstRestored) {
            $firstRestored = $true
            Test-PauseHook -PhaseName 'after_first_restore_move'
        }
    }

    foreach ($rel in $oldPaths) {
        $livePath = Get-SafeUpdatePath -Root $TargetRoot -RelativePath $rel
        if (!(Test-Path -LiteralPath $livePath) -or (Get-PathFingerprint -Path $livePath) -cne $verified[$rel]) {
            throw "Recovery verification failed: restored path does not match: $rel"
        }
    }
    foreach ($rel in $Plan.plannedPaths) {
        if ($rel -in $oldPaths) { continue }
        $livePath = Get-SafeUpdatePath -Root $TargetRoot -RelativePath $rel
        if (Test-Path -LiteralPath $livePath) { Remove-UpdatePath -Path $livePath }
    }
    return $verified
}

function Read-UpdateJournal {
    param([string]$Path)
    try {
        if (Test-Path -LiteralPath $Path -PathType Leaf) {
            return (Get-Content -LiteralPath $Path -Raw -Encoding UTF8 | ConvertFrom-Json -ErrorAction Stop)
        }
    } catch {
        Write-Warning 'Update journal is corrupt or unreadable.'
    }
    return $null
}

function Assert-UpdatePlan {
    param($Plan)
    if ($Plan.schemaVersion -notin @(2, 3) -or $Plan.phase -notin @('swapping', 'committed', 'rolled_back') -or
        $null -eq $Plan.plannedPaths -or $null -eq $Plan.hadExistingPaths -or
        @($Plan.plannedPaths | Where-Object { $_ -notin $allManagedPaths }).Count -ne 0 -or
        @($Plan.hadExistingPaths | Where-Object { $_ -notin $Plan.plannedPaths }).Count -ne 0) {
        throw 'Recovery verification failed: the update journal is invalid.'
    }
}

function Remove-UpdateRecoveryFiles {
    param([string]$BackupRoot, [string]$StageRoot)
    foreach ($dir in @($StageRoot, $BackupRoot)) {
        if ($dir -and (Test-Path -LiteralPath $dir -PathType Container)) {
            Remove-UpdatePath -Path $dir
        }
    }
    if (Test-Path -LiteralPath $statePath) {
        Remove-Item -LiteralPath $statePath -Force
    }
}

function Invoke-StartupRecovery {
    param([string]$TargetRoot, [switch]$Quiet)
    $journalExists = Test-Path -LiteralPath $statePath
    $backups = @(Get-ChildItem -LiteralPath $TargetRoot -Force -Directory -Filter '.update-backup-*')
    $stages = @(Get-ChildItem -LiteralPath $TargetRoot -Force -Directory -Filter '.update-stage-*')
    if (-not $journalExists -and $backups.Count -eq 0 -and $stages.Count -eq 0) { return }
    if ($backups.Count -gt 1 -or $stages.Count -gt 1) {
        throw 'Recovery verification failed: multiple interrupted updates require manual recovery.'
    }
    if (-not $journalExists -and $stages.Count -eq 1) {
        $stage = Get-UpdateDirectory -TargetRoot $TargetRoot -Path $stages[0].FullName -Kind 'stage'
        $backup = if ($backups.Count -eq 1) {
            Get-UpdateDirectory -TargetRoot $TargetRoot -Path $backups[0].FullName -Kind 'backup'
        }
        if ((Test-Path -LiteralPath (Get-SafeUpdatePath -Root $stage -RelativePath '.preparing') -PathType Leaf) -and
            (!$backup -or @(Get-ChildItem -LiteralPath $backup -Force).Count -eq 0)) {
            Remove-UpdateRecoveryFiles -BackupRoot $backup -StageRoot $stage
            return
        }
    }

    if (-not $Quiet) { Write-Output 'Detected interrupted previous update; verifying recovery data...' }
    $plan = Read-UpdateJournal -Path $statePath
    if ($null -eq $plan) {
        if ($backups.Count -eq 0) {
            throw 'Recovery verification failed: no application backup was found for the incomplete update.'
        }
        $backup = Get-UpdateDirectory -TargetRoot $TargetRoot -Path $backups[0].FullName -Kind 'backup'
        $copyOfPlan = Get-SafeUpdatePath -Root $backup -RelativePath '.recovery-plan.json'
        if (Test-Path -LiteralPath $copyOfPlan) {
            $plan = Read-UpdateJournal -Path $copyOfPlan
            if ($null -eq $plan) { throw 'Recovery verification failed: the backup plan cannot be read.' }
        } else {
            # Pre-v3 packages have no second plan. Restore the old material that is identifiable.
            $old = @(Get-PresentManagedPaths -RootDir $backup)
            if ($old.Count -eq 0 -or $stages.Count -ne 0) {
                throw 'Recovery verification failed: the original installation cannot be established from this backup.'
            }
            $plan = [pscustomobject]@{
                schemaVersion = 2; phase = 'swapping'; backupDir = $backup; stageDir = $null
                plannedPaths = $old; hadExistingPaths = $old
            }
        }
    }

    Assert-UpdatePlan -Plan $plan
    $backup = Get-UpdateDirectory -TargetRoot $TargetRoot -Path $plan.backupDir -Kind 'backup'
    $stage = Get-UpdateDirectory -TargetRoot $TargetRoot -Path $plan.stageDir -Kind 'stage'
    if (($backups.Count -eq 1 -and $backup -ine $backups[0].FullName) -or
        ($stages.Count -eq 1 -and $stage -ine $stages[0].FullName)) {
        throw 'Recovery verification failed: journal and recovery directory names differ.'
    }
    if ($plan.phase -eq 'swapping') {
        $verified = Restore-FromBackupReconciled -TargetRoot $TargetRoot -BackupRoot $backup -StageRoot $stage -Plan $plan
        Write-UpdateJournalAtomic -Path $statePath -State @{
            schemaVersion = 3; phase = 'rolled_back'; backupDir = $backup; stageDir = $stage
            plannedPaths = @($plan.plannedPaths); hadExistingPaths = @($plan.hadExistingPaths)
            previousFingerprints = $verified
        }
        Write-Output 'Verified the previous application files.'
    } else {
        $expectedPaths = if ($plan.phase -eq 'committed') { @($plan.plannedPaths) } else { @($plan.hadExistingPaths) }
        foreach ($rel in $expectedPaths) {
            $livePath = Get-SafeUpdatePath -Root $TargetRoot -RelativePath $rel
            $fingerprint = if ($plan.phase -eq 'rolled_back') { $plan.previousFingerprints.$rel } else { $plan.nextFingerprints.$rel }
            if (!(Test-Path -LiteralPath $livePath) -or ($plan.schemaVersion -eq 3 -and
                (!$fingerprint -or (Get-PathFingerprint -Path $livePath) -cne $fingerprint))) {
                throw "Recovery verification failed: expected application path did not verify: $rel"
            }
        }
    }
    Remove-UpdateRecoveryFiles -BackupRoot $backup -StageRoot $stage
}
function Invoke-Install {
    Invoke-StartupRecovery -TargetRoot $resolvedInstall

    # 2. Stop any running Labelvion instance in the target directory.
    $existingStop = Join-Path $resolvedInstall 'scripts\stop.ps1'
    if (Test-Path -LiteralPath $existingStop -PathType Leaf) {
        Write-Output 'Stopping any running Labelvion instance in the target directory...'
        & $existingStop
    }

    # 3. Back up existing user data before upgrading.
    $existingDb = Join-Path $DataDir 'openlabel.sqlite3'
    if (-not $SkipBackup -and (Test-Path -LiteralPath $existingDb -PathType Leaf)) {
        $backupRoot = Join-Path (Split-Path $DataDir -Parent) 'backups'
        $stamp = (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + [guid]::NewGuid().ToString('N').Substring(0, 8)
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
    $previousFingerprints = @{}
    $nextFingerprints = @{}
    $plan = $null

    try {
        if ($isSeparateInstall) {
            $stamp = (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + ([guid]::NewGuid().ToString('N').Substring(0, 8))
            $stageDir = Join-Path $resolvedInstall ".update-stage-$stamp"
            $rollbackDir = Join-Path $resolvedInstall ".update-backup-$stamp"
            New-Item -ItemType Directory -Path $stageDir -Force | Out-Null
            $preparing = Join-Path $stageDir '.preparing'
            Write-UpdateJournalAtomic -Path $preparing -State @{ phase = 'preparing' }

            Write-Output "Staging Labelvion files in $stageDir..."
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
            foreach ($required in @('frontend\dist\index.html', 'scripts\setup-python.ps1', 'backend\labelvion\main.py')) {
                if (!(Test-Path -LiteralPath (Join-Path $stageDir $required) -PathType Leaf)) {
                    throw "Staged update is missing required file: $required"
                }
            }

            # Snapshot pre-existing paths BEFORE any move, then persist write-ahead atomic journal!
            foreach ($rel in $plannedPaths) {
                $nextFingerprints[$rel] = Get-PathFingerprint -Path (Get-SafeUpdatePath -Root $stageDir -RelativePath $rel)
                $livePath = Get-SafeUpdatePath -Root $resolvedInstall -RelativePath $rel
                if (Test-Path -LiteralPath $livePath) {
                    $hadExistingPaths.Add($rel) | Out-Null
                    $previousFingerprints[$rel] = Get-PathFingerprint -Path $livePath
                }
            }
            New-Item -ItemType Directory -Path $rollbackDir -Force | Out-Null
            $plan = @{
                schemaVersion = 3
                phase = 'swapping'
                stageDir = $stageDir
                backupDir = $rollbackDir
                plannedPaths = @($plannedPaths)
                hadExistingPaths = @($hadExistingPaths)
                previousFingerprints = $previousFingerprints
                nextFingerprints = $nextFingerprints
            }
            Write-UpdateJournalAtomic -Path (Join-Path $rollbackDir '.recovery-plan.json') -State $plan
            Write-UpdateJournalAtomic -Path $statePath -State $plan
            Remove-Item -LiteralPath $preparing -Force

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
            Write-Output "Activating staged Labelvion files in $resolvedInstall..."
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
            $shortcutDir = Join-Path $programsDir 'Labelvion'
            New-Item -ItemType Directory -Path $shortcutDir -Force | Out-Null
            $shell = New-Object -ComObject WScript.Shell
            $launchShortcut = $shell.CreateShortcut((Join-Path $shortcutDir 'Labelvion.lnk'))
            $launchShortcut.TargetPath = Join-Path $resolvedInstall 'Labelvion.cmd'
            $launchShortcut.WorkingDirectory = $resolvedInstall
            $launchShortcut.Description = 'Start Labelvion local dataset annotation platform'
            $icon = Join-Path $resolvedInstall 'frontend\dist\labelvion.ico'
            if (Test-Path -LiteralPath $icon -PathType Leaf) { $launchShortcut.IconLocation = "$icon,0" }
            $launchShortcut.Save()

            $stopShortcut = $shell.CreateShortcut((Join-Path $shortcutDir 'Stop Labelvion.lnk'))
            $stopShortcut.TargetPath = Join-Path $resolvedInstall 'Stop-Labelvion.cmd'
            $stopShortcut.WorkingDirectory = $resolvedInstall
            $stopShortcut.Description = 'Stop Labelvion local service'
            $stopShortcut.Save()
            Write-Output "Start Menu shortcuts created in $shortcutDir"

            $desktopDir = [Environment]::GetFolderPath('Desktop')
            if ($desktopDir -and (Test-Path -LiteralPath $desktopDir -PathType Container)) {
                $desktopShortcut = $shell.CreateShortcut((Join-Path $desktopDir 'Labelvion.lnk'))
                $desktopShortcut.TargetPath = Join-Path $resolvedInstall 'Labelvion.cmd'
                $desktopShortcut.WorkingDirectory = $resolvedInstall
                $desktopShortcut.Description = 'Start Labelvion local dataset annotation platform'
                if (Test-Path -LiteralPath $icon -PathType Leaf) { $desktopShortcut.IconLocation = "$icon,0" }
                $desktopShortcut.Save()
                Write-Output "Desktop shortcut created at $(Join-Path $desktopDir 'Labelvion.lnk')"
            }
        } else {
            Write-Output 'Shortcuts were not created or modified because -CreateShortcut was not specified.'
        }

        if ($isSeparateInstall) {
            $committed = $plan.Clone()
            $committed.phase = 'committed'
            Write-UpdateJournalAtomic -Path $statePath -State $committed
            Test-PauseHook -PhaseName 'before_commit_cleanup'
        }
    } catch {
        $originalError = $_
        if ($isSeparateInstall) {
            if ((Test-Path -LiteralPath $statePath) -or
                ($rollbackDir -and (Test-Path -LiteralPath (Join-Path $rollbackDir '.recovery-plan.json')))) {
                Invoke-StartupRecovery -TargetRoot $resolvedInstall
            } else {
                # Neither journal exists, so this attempt did not move a live path.
                Remove-UpdateRecoveryFiles -BackupRoot $rollbackDir -StageRoot $stageDir
            }
        }
        throw $originalError
    }

    if ($isSeparateInstall) { Invoke-StartupRecovery -TargetRoot $resolvedInstall -Quiet }
    Write-Output "Labelvion installation complete."
    Write-Output "  Application: $resolvedInstall"
    Write-Output "  User data:   $DataDir (preserved)"
    Write-Output "Launch Labelvion using the Desktop/Start Menu shortcut or $(Join-Path $resolvedInstall 'Labelvion.cmd')."
    Write-Output "Optional AI Runtime: run $(Join-Path $resolvedInstall 'Install-AI-Runtime.cmd') when you want local ONNX inference."
}

$updateLockPath = Get-SafeUpdatePath -Root $resolvedInstall -RelativePath '.openlabel-update.lock'
$null = Get-SafeUpdatePath -Root $resolvedInstall -RelativePath '.update-state.json'
try {
    $updateLock = [IO.File]::Open($updateLockPath, [IO.FileMode]::OpenOrCreate, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)
} catch [IO.IOException] {
    throw 'Cannot lock this application installation. Another update may be in progress.'
}
try { Invoke-Install }
finally { $updateLock.Dispose() }
