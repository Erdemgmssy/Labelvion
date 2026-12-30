[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$runDirectory = Join-Path (Split-Path $PSScriptRoot -Parent) '.run'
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
