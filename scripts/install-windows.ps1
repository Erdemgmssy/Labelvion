[CmdletBinding()]
param(
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA 'OpenLabel\app'),
    [string]$DataDir = $(if ($env:OPENLABEL_DATA_DIR) { $env:OPENLABEL_DATA_DIR } else { Join-Path $env:LOCALAPPDATA 'OpenLabel\data' }),
    [switch]$SkipBackup,
    [switch]$CreateShortcut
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

$existingStop = Join-Path $resolvedInstall 'scripts\stop.ps1'
if (Test-Path -LiteralPath $existingStop -PathType Leaf) {
    Write-Output 'Stopping any running OpenLabel instance in the target directory...'
    & $existingStop
}

$existingDb = Join-Path $DataDir 'openlabel.sqlite3'
if (-not $SkipBackup -and (Test-Path -LiteralPath $existingDb -PathType Leaf)) {
    $backupRoot = Join-Path (Split-Path $DataDir -Parent) 'backups'
    $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
    $backupPath = Join-Path $backupRoot "pre-upgrade-$stamp"
    New-Item -ItemType Directory -Path $backupRoot -Force | Out-Null
    Copy-Item -LiteralPath $DataDir -Destination $backupPath -Recurse -Force
    Write-Output "Existing data backed up to $backupPath"
}

if ($resolvedSource.ToLowerInvariant() -ne $resolvedInstall.ToLowerInvariant()) {
    Write-Output "Installing OpenLabel files to $resolvedInstall..."
    foreach ($folder in @('backend\openlabel', 'backend\requirements', 'frontend\dist', 'scripts')) {
        $src = Join-Path $resolvedSource $folder
        $dst = Join-Path $resolvedInstall $folder
        if (Test-Path -LiteralPath $dst) {
            Remove-Item -LiteralPath $dst -Recurse -Force
        }
        $dstParent = Split-Path $dst -Parent
        New-Item -ItemType Directory -Path $dstParent -Force | Out-Null
        Copy-Item -LiteralPath $src -Destination $dst -Recurse -Force
    }

    foreach ($file in @(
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
    )) {
        $srcFile = Join-Path $resolvedSource $file
        if (Test-Path -LiteralPath $srcFile -PathType Leaf) {
            $dstFile = Join-Path $resolvedInstall $file
            $dstFileParent = Split-Path $dstFile -Parent
            New-Item -ItemType Directory -Path $dstFileParent -Force | Out-Null
            Copy-Item -LiteralPath $srcFile -Destination $dstFile -Force
        }
    }
}

$toolsSource = Join-Path $resolvedSource '.tools'
$setupArgs = @{ RuntimeOnly = $true }
if ((Test-Path -LiteralPath $toolsSource -PathType Container) -and ($resolvedSource.ToLowerInvariant() -ne $resolvedInstall.ToLowerInvariant())) {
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

Write-Output "OpenLabel installation complete."
Write-Output "  Application: $resolvedInstall"
Write-Output "  User data:   $DataDir (preserved)"
Write-Output "Double-click OpenLabel.cmd to launch."
