[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$localPython = Join-Path $root '.venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $localPython -PathType Leaf)) {
    $candidates = @()
    if ($env:LABELVION_INSTALL_DIR) { $candidates += $env:LABELVION_INSTALL_DIR }
    if ($env:LOCALAPPDATA) {
        $candidates += (Join-Path $env:LOCALAPPDATA 'Labelvion\app')
        $candidates += (Join-Path $env:LOCALAPPDATA 'OpenLabel\app')
    }
    foreach ($candidate in $candidates) {
        if (-not $candidate) { continue }
        $candidateRoot = [IO.Path]::GetFullPath($candidate).TrimEnd('\')
        $currentRoot = [IO.Path]::GetFullPath($root).TrimEnd('\')
        if ($candidateRoot -ieq $currentRoot) { continue }
        $candidatePython = Join-Path $candidateRoot '.venv\Scripts\python.exe'
        $candidateStop = Join-Path $candidateRoot 'scripts\stop.ps1'
        if ((Test-Path -LiteralPath $candidatePython -PathType Leaf) -and (Test-Path -LiteralPath $candidateStop -PathType Leaf)) {
            Write-Output "Stopping installed Labelvion in $candidateRoot"
            & $candidateStop
            exit $LASTEXITCODE
        }
    }
}
$runDirectory = Join-Path $root '.run'
$statePath = Join-Path $runDirectory 'processes.json'
. (Join-Path $PSScriptRoot 'process-state.ps1')

$lock = Enter-LabelvionRunLock
try {
    $records = @(Read-LabelvionProcesses)
    [array]::Reverse($records)
    Stop-LabelvionProcesses -Records $records
    Write-Output 'Labelvion is stopped.'
} finally {
    $lock.Dispose()
}
