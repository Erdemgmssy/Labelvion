function Enter-LabelvionRunLock {
    New-Item -ItemType Directory -Path $runDirectory -Force | Out-Null
    return [IO.File]::Open((Join-Path $runDirectory 'lock'), 'OpenOrCreate', 'ReadWrite', 'None')
}

function Read-LabelvionProcesses {
    if (Test-Path -LiteralPath $statePath -PathType Leaf) {
        Get-Content -LiteralPath $statePath -Raw | ConvertFrom-Json
    }
}

function Get-LabelvionProcess {
    param($Record)

    $process = Get-Process -Id $Record.ProcessId -ErrorAction SilentlyContinue
    if ($process -and $process.Path -eq $Record.Executable -and
        $process.StartTime.ToFileTimeUtc() -eq $Record.StartedAt) {
        return $process
    }
}

function Stop-LabelvionProcesses {
    param($Records)

    foreach ($record in $Records) {
        $process = Get-LabelvionProcess $record
        $signal = $null
        if ($process) {
            if ($record.StopFile -match '^stop-[a-f0-9]{32}\.signal$') {
                $signal = Join-Path $runDirectory $record.StopFile
                New-Item -ItemType File -Path $signal -Force | Out-Null
                $null = $process.WaitForExit(16000)
            }
            if (Get-LabelvionProcess $record) {
                & taskkill.exe /PID $process.Id /T /F 2>&1 | Out-Null
                if ($LASTEXITCODE -ne 0 -and (Get-LabelvionProcess $record)) {
                    throw "Could not stop the Labelvion process $($process.Id)."
                }
                if (!$process.WaitForExit(5000)) {
                    throw "The Labelvion process $($process.Id) did not exit."
                }
            }
        }
        if ($signal -and (Test-Path -LiteralPath $signal)) {
            Remove-Item -LiteralPath $signal
        }
    }
    if (Test-Path -LiteralPath $statePath) {
        Remove-Item -LiteralPath $statePath
    }
}
