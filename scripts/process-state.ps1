function Enter-OpenLabelRunLock {
    New-Item -ItemType Directory -Path $runDirectory -Force | Out-Null
    return [IO.File]::Open((Join-Path $runDirectory 'lock'), 'OpenOrCreate', 'ReadWrite', 'None')
}

function Read-OpenLabelProcesses {
    if (Test-Path -LiteralPath $statePath -PathType Leaf) {
        Get-Content -LiteralPath $statePath -Raw | ConvertFrom-Json
    }
}

function Get-OpenLabelProcess {
    param($Record)

    $process = Get-Process -Id $Record.ProcessId -ErrorAction SilentlyContinue
    if ($process -and $process.Path -eq $Record.Executable -and
        $process.StartTime.ToFileTimeUtc() -eq $Record.StartedAt) {
        return $process
    }
}

function Stop-OpenLabelProcesses {
    param($Records)

    foreach ($record in $Records) {
        $process = Get-OpenLabelProcess $record
        if ($process) {
            & taskkill.exe /PID $process.Id /T /F 2>&1 | Out-Null
            if ($LASTEXITCODE -ne 0 -and (Get-OpenLabelProcess $record)) {
                throw "Could not stop the OpenLabel process $($process.Id)."
            }
            if (!$process.WaitForExit(5000)) {
                throw "The OpenLabel process $($process.Id) did not exit."
            }
        }
    }
    if (Test-Path -LiteralPath $statePath) {
        Remove-Item -LiteralPath $statePath
    }
}
