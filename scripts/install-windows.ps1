[CmdletBinding()]
param(
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA 'OpenLabel\app'),
    [string]$DataDir = $(if ($env:OPENLABEL_DATA_DIR) { $env:OPENLABEL_DATA_DIR } else { Join-Path $env:LOCALAPPDATA 'OpenLabel\data' }),
    [switch]$SkipBackup,
    [switch]$CreateShortcut,
    [switch]$SimulateFailureAfterSwap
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
$statePath = Join-Path $resolvedInstall '.update-state.json'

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

function Restore-FromRollback {
    param(
        [string]$TargetRoot,
        [string]$BackupRoot,
        [string[]]$MovedPaths
    )
    foreach ($rel in $MovedPaths) {
        $livePath = Join-Path $TargetRoot $rel
        $bakPath = Join-Path $BackupRoot $rel
        if (Test-Path -LiteralPath $bakPath) {
            if (Test-Path -LiteralPath $livePath) {
                Remove-Item -LiteralPath $livePath -Recurse -Force
            }
            $liveParent = Split-Path $livePath -Parent
            New-Item -ItemType Directory -Path $liveParent -Force | Out-Null
            Move-Item -LiteralPath $bakPath -Destination $livePath -Force
        }
    }
}

function Write-UpdateState {
    param(
        [string]$Path,
        [hashtable]$State
    )
    $json = $State | ConvertTo-Json -Depth 4
    [IO.File]::WriteAllText($Path, $json, [Text.UTF8Encoding]::new($false))
}

# 1. Recover automatically if a previous update was interrupted mid-swap.
if (Test-Path -LiteralPath $statePath -PathType Leaf) {
    Write-Output 'Detected interrupted previous update; recovering previous working version...'
    try {
        $prevState = Get-Content -LiteralPath $statePath -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($prevState.phase -eq 'swapping' -and $prevState.backupDir -and (Test-Path -LiteralPath $prevState.backupDir)) {
            $backedUp = @()
            if ($prevState.backedUpPaths) { $backedUp = @($prevState.backedUpPaths) }
            Restore-FromRollback -TargetRoot $resolvedInstall -BackupRoot $prevState.backupDir -MovedPaths $backedUp
            if ($prevState.swappedNewPaths) {
                foreach ($rel in @($prevState.swappedNewPaths)) {
                    if ($backedUp -notcontains $rel) {
                        $newOnly = Join-Path $resolvedInstall $rel
                        if (Test-Path -LiteralPath $newOnly) {
                            Remove-Item -LiteralPath $newOnly -Recurse -Force
                        }
                    }
                }
            }
            Write-Output 'Recovered previous application files from rollback backup.'
        }
        if ($prevState.stageDir -and (Test-Path -LiteralPath $prevState.stageDir)) {
            Remove-Item -LiteralPath $prevState.stageDir -Recurse -Force -ErrorAction SilentlyContinue
        }
        if ($prevState.backupDir -and (Test-Path -LiteralPath $prevState.backupDir)) {
            Remove-Item -LiteralPath $prevState.backupDir -Recurse -Force -ErrorAction SilentlyContinue
        }
    } finally {
        Remove-Item -LiteralPath $statePath -Force -ErrorAction SilentlyContinue
    }
}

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

# 4. Staged, rollback-safe file update when installing to a separate target directory.
$isSeparateInstall = $resolvedSource.ToLowerInvariant() -ne $resolvedInstall.ToLowerInvariant()
$stageDir = $null
$rollbackDir = $null
$backedUpPaths = New-Object System.Collections.Generic.List[string]
$swappedNewPaths = New-Object System.Collections.Generic.List[string]
$swapped = $false

try {
    if ($isSeparateInstall) {
        $stamp = (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + ([guid]::NewGuid().ToString('N').Substring(0, 8))
        $stageDir = Join-Path $resolvedInstall ".update-stage-$stamp"
        $rollbackDir = Join-Path $resolvedInstall ".update-backup-$stamp"
        New-Item -ItemType Directory -Path $stageDir -Force | Out-Null

        Write-Output "Staging OpenLabel files in $stageDir..."
        $stagedPaths = New-Object System.Collections.Generic.List[string]
        foreach ($folder in $updateFolders) {
            $src = Join-Path $resolvedSource $folder
            $dst = Join-Path $stageDir $folder
            New-Item -ItemType Directory -Path (Split-Path $dst -Parent) -Force | Out-Null
            Copy-Item -LiteralPath $src -Destination $dst -Recurse -Force
            $stagedPaths.Add($folder) | Out-Null
        }
        foreach ($file in $updateFiles) {
            $srcFile = Join-Path $resolvedSource $file
            if (Test-Path -LiteralPath $srcFile -PathType Leaf) {
                $dstFile = Join-Path $stageDir $file
                New-Item -ItemType Directory -Path (Split-Path $dstFile -Parent) -Force | Out-Null
                Copy-Item -LiteralPath $srcFile -Destination $dstFile -Force
                $stagedPaths.Add($file) | Out-Null
            }
        }

        # Verify critical staged files exist before touching the live installation.
        foreach ($required in @('frontend\dist\index.html', 'scripts\setup-python.ps1', 'backend\openlabel\main.py')) {
            if (!(Test-Path -LiteralPath (Join-Path $stageDir $required) -PathType Leaf)) {
                throw "Staged update is missing required file: $required"
            }
        }

        New-Item -ItemType Directory -Path $rollbackDir -Force | Out-Null
        Write-UpdateState -Path $statePath -State @{
            phase = 'swapping'
            stageDir = $stageDir
            backupDir = $rollbackDir
            backedUpPaths = @()
            swappedNewPaths = @()
        }

        # Move existing live items into rollback backup.
        foreach ($rel in $stagedPaths) {
            $livePath = Join-Path $resolvedInstall $rel
            if (Test-Path -LiteralPath $livePath) {
                Move-ItemRelative -FromRoot $resolvedInstall -ToRoot $rollbackDir -RelativePath $rel
                $backedUpPaths.Add($rel) | Out-Null
                Write-UpdateState -Path $statePath -State @{
                    phase = 'swapping'
                    stageDir = $stageDir
                    backupDir = $rollbackDir
                    backedUpPaths = @($backedUpPaths)
                    swappedNewPaths = @($swappedNewPaths)
                }
            }
        }

        # Move staged items into live installation.
        Write-Output "Activating staged OpenLabel files in $resolvedInstall..."
        foreach ($rel in $stagedPaths) {
            Move-ItemRelative -FromRoot $stageDir -ToRoot $resolvedInstall -RelativePath $rel
            $swappedNewPaths.Add($rel) | Out-Null
            Write-UpdateState -Path $statePath -State @{
                phase = 'swapping'
                stageDir = $stageDir
                backupDir = $rollbackDir
                backedUpPaths = @($backedUpPaths)
                swappedNewPaths = @($swappedNewPaths)
            }
        }
        $swapped = $true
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

    # Commit complete: remove temporary staging, rollback backup, and state marker.
    if ($stageDir -and (Test-Path -LiteralPath $stageDir)) {
        Remove-Item -LiteralPath $stageDir -Recurse -Force -ErrorAction SilentlyContinue
    }
    if ($rollbackDir -and (Test-Path -LiteralPath $rollbackDir)) {
        Remove-Item -LiteralPath $rollbackDir -Recurse -Force -ErrorAction SilentlyContinue
    }
    if (Test-Path -LiteralPath $statePath) {
        Remove-Item -LiteralPath $statePath -Force -ErrorAction SilentlyContinue
    }
} catch {
    $originalError = $_
    if ($isSeparateInstall -and $rollbackDir -and (Test-Path -LiteralPath $rollbackDir)) {
        Write-Warning "Update failed ($($originalError.Exception.Message)). Rolling back to previous working version..."
        foreach ($rel in $swappedNewPaths) {
            if (-not $backedUpPaths.Contains($rel)) {
                $newOnly = Join-Path $resolvedInstall $rel
                if (Test-Path -LiteralPath $newOnly) {
                    Remove-Item -LiteralPath $newOnly -Recurse -Force -ErrorAction SilentlyContinue
                }
            }
        }
        Restore-FromRollback -TargetRoot $resolvedInstall -BackupRoot $rollbackDir -MovedPaths @($backedUpPaths)
        Remove-Item -LiteralPath $rollbackDir -Recurse -Force -ErrorAction SilentlyContinue
    }
    if ($stageDir -and (Test-Path -LiteralPath $stageDir)) {
        Remove-Item -LiteralPath $stageDir -Recurse -Force -ErrorAction SilentlyContinue
    }
    if (Test-Path -LiteralPath $statePath) {
        Remove-Item -LiteralPath $statePath -Force -ErrorAction SilentlyContinue
    }
    throw $originalError
}

Write-Output "OpenLabel installation complete."
Write-Output "  Application: $resolvedInstall"
Write-Output "  User data:   $DataDir (preserved)"
Write-Output "Double-click OpenLabel.cmd to launch."
