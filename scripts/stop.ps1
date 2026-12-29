[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$runDirectory = Join-Path (Split-Path $PSScriptRoot -Parent) '.run'
$statePath = Join-Path $runDirectory 'processes.json'
. (Join-Path $PSScriptRoot 'process-state.ps1')

$lock = Enter-OpenLabelRunLock
try {
    $records = @(Read-OpenLabelProcesses)
    [array]::Reverse($records)
    Stop-OpenLabelProcesses -Records $records
    Write-Output 'OpenLabel is stopped.'
} finally {
    $lock.Dispose()
}
