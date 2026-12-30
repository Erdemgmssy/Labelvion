[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'

function Test-LabelvionPortListening {
    param([int]$Port = 8000)

    $client = New-Object Net.Sockets.TcpClient
    try {
        $iar = $client.BeginConnect([Net.IPAddress]::Loopback, $Port, $null, $null)
        if ($iar.AsyncWaitHandle.WaitOne(250, $false)) {
            $client.EndConnect($iar)
            return $true
        }
        return $false
    } catch {
        return $false
    } finally {
        $client.Close()
    }
}

$root = Split-Path $PSScriptRoot -Parent
$localPython = Join-Path $root '.venv\Scripts\python.exe'
. (Join-Path $PSScriptRoot 'process-state.ps1')

if (!(Test-Path -LiteralPath $localPython -PathType Leaf)) {
    $currentRoot = [IO.Path]::GetFullPath($root).TrimEnd('\')

    if ($env:LABELVION_INSTALL_DIR) {
        $explicitRoot = [IO.Path]::GetFullPath($env:LABELVION_INSTALL_DIR).TrimEnd('\')
        $explicitPython = Join-Path $explicitRoot '.venv\Scripts\python.exe'
        $explicitStop = Join-Path $explicitRoot 'scripts\stop.ps1'
        if ($explicitRoot -ine $currentRoot -and
            (Test-Path -LiteralPath $explicitPython -PathType Leaf) -and
            (Test-Path -LiteralPath $explicitStop -PathType Leaf)) {
            Write-Output "Stopping installed Labelvion in $explicitRoot"
            & $explicitStop
            exit $LASTEXITCODE
        }
        throw "LABELVION_INSTALL_DIR does not contain a valid Labelvion installation: $explicitRoot"
    }

    $candidates = @()
    if ($env:LOCALAPPDATA) {
        $candidates += (Join-Path $env:LOCALAPPDATA 'Labelvion\app')
        $candidates += (Join-Path $env:LOCALAPPDATA 'OpenLabel\app')
    }

    $activeCandidates = @()
    foreach ($candidate in $candidates) {
        if (-not $candidate) { continue }
        $candidateRoot = [IO.Path]::GetFullPath($candidate).TrimEnd('\')
        if ($candidateRoot -ieq $currentRoot) { continue }
        $candidatePython = Join-Path $candidateRoot '.venv\Scripts\python.exe'
        $candidateStop = Join-Path $candidateRoot 'scripts\stop.ps1'
        $candidateState = Join-Path $candidateRoot '.run\processes.json'
        if (!(Test-Path -LiteralPath $candidatePython -PathType Leaf) -or
            !(Test-Path -LiteralPath $candidateStop -PathType Leaf) -or
            !(Test-Path -LiteralPath $candidateState -PathType Leaf)) {
            continue
        }
        $savedStatePath = $statePath
        $statePath = $candidateState
        try {
            $hasLive = $false
            foreach ($rec in @(Read-LabelvionProcesses)) {
                if (Get-LabelvionProcess $rec) {
                    $hasLive = $true
                    break
                }
            }
            if ($hasLive) {
                $activeCandidates += $candidateRoot
            }
        } finally {
            $statePath = $savedStatePath
        }
    }

    if ($activeCandidates.Count -gt 1) {
        $listed = $activeCandidates -join ', '
        throw "Multiple running Labelvion installations detected ($listed). Set LABELVION_INSTALL_DIR to the target you want to stop."
    }
    if ($activeCandidates.Count -eq 1) {
        $target = $activeCandidates[0]
        Write-Output "Stopping running Labelvion in $target"
        & (Join-Path $target 'scripts\stop.ps1')
        exit $LASTEXITCODE
    }
    if (Test-LabelvionPortListening -Port 8000) {
        throw 'A service is still listening on 127.0.0.1:8000, but it does not belong to a default Labelvion installation. Stop it from its own installed folder or set LABELVION_INSTALL_DIR.'
    }
    Write-Output 'No running Labelvion service was found.'
    exit 0
}

$runDirectory = Join-Path $root '.run'
$statePath = Join-Path $runDirectory 'processes.json'

$lock = Enter-LabelvionRunLock
try {
    $records = @(Read-LabelvionProcesses)
    [array]::Reverse($records)
    Stop-LabelvionProcesses -Records $records

    # Verify all recorded processes really exited
    $stillAlive = @()
    foreach ($rec in $records) {
        if (Get-LabelvionProcess $rec) {
            $stillAlive += $rec.ProcessId
        }
    }
    if ($stillAlive.Count -gt 0) {
        throw "Labelvion could not stop process(es): $($stillAlive -join ', ')."
    }

    # Verify port 8000 is no longer listening before reporting success
    $waitTimer = [Diagnostics.Stopwatch]::StartNew()
    while ($waitTimer.Elapsed.TotalSeconds -lt 3 -and (Test-LabelvionPortListening -Port 8000)) {
        Start-Sleep -Milliseconds 150
    }
    if (Test-LabelvionPortListening -Port 8000) {
        throw 'A service is still listening on 127.0.0.1:8000 after stopping this installation.'
    }
    Write-Output 'Labelvion is stopped.'
} finally {
    $lock.Dispose()
}
