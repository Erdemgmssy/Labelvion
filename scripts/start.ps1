[CmdletBinding()]
param(
    [switch]$Production,
    [switch]$OpenBrowser,
    [string]$NodeExecutable
)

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
        $candidateStart = Join-Path $candidateRoot 'scripts\start.ps1'
        if ((Test-Path -LiteralPath $candidatePython -PathType Leaf) -and (Test-Path -LiteralPath $candidateStart -PathType Leaf)) {
            Write-Output "Launching installed Labelvion from $candidateRoot"
            $delegateArgs = @{}
            if ($Production) { $delegateArgs['Production'] = $true }
            if ($OpenBrowser) { $delegateArgs['OpenBrowser'] = $true }
            if ($NodeExecutable) { $delegateArgs['NodeExecutable'] = $NodeExecutable }
            & $candidateStart @delegateArgs
            exit $LASTEXITCODE
        }
    }
}
$runDirectory = Join-Path $root '.run'
$statePath = Join-Path $runDirectory 'processes.json'
$python = $localPython
$frontend = Join-Path $root 'frontend'
$backend = Join-Path $root 'backend'
. (Join-Path $PSScriptRoot 'process-state.ps1')

function Test-LabelvionHealth {
    param([string]$Url)

    try {
        if ($PSVersionTable.PSVersion.Major -ge 6) {
            $health = Invoke-RestMethod -Uri "$Url/api/v1/health" -TimeoutSec 2 -NoProxy
            return ($health.status -eq 'ok' -and $health.database -eq 'ok')
        }
        $request = [Net.HttpWebRequest]::Create("$Url/api/v1/health")
        $request.Timeout = 2000
        $request.Proxy = [Net.GlobalProxySelection]::GetEmptyWebProxy()
        $response = $request.GetResponse()
        try {
            $reader = New-Object IO.StreamReader($response.GetResponseStream())
            try {
                $health = $reader.ReadToEnd() | ConvertFrom-Json
                return ($health.status -eq 'ok' -and $health.database -eq 'ok')
            } finally {
                $reader.Dispose()
            }
        } finally {
            $response.Dispose()
        }
    } catch {
        return $false
    }
}

function Assert-PortAvailable {
    param([int]$Port)

    $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, $Port)
    try {
        $listener.ExclusiveAddressUse = $true
        $listener.Start()
    } catch {
        throw "Labelvion cannot bind to 127.0.0.1:$Port. Check whether another process is using the port."
    } finally {
        $listener.Stop()
    }
}

function Start-LabelvionProcess {
    param([string]$Name, [string]$Executable, [string[]]$Arguments, [string]$Directory, [string]$StopFile)

    $process = Start-Process -FilePath $Executable -ArgumentList $Arguments -WorkingDirectory $Directory `
        -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput (Join-Path $runDirectory "$Name.out.log") `
        -RedirectStandardError (Join-Path $runDirectory "$Name.err.log")
    if ($process.HasExited) {
        throw "$Name exited during startup. Check .run/$Name.err.log."
    }
    $processRecord = [pscustomobject]@{
        ProcessId = $process.Id
        Executable = $Executable
        StartedAt = $process.StartTime.ToFileTimeUtc()
        StopFile = $StopFile
    }
    $records.Add($processRecord)
    ConvertTo-Json -InputObject $records.ToArray() | Set-Content -LiteralPath $statePath -Encoding utf8
    return $process
}

function Wait-LabelvionHealth {
    param([string]$Url, [Diagnostics.Process]$Process)

    $timer = [Diagnostics.Stopwatch]::StartNew()
    while ($timer.Elapsed.TotalSeconds -lt 30 -and !$Process.HasExited) {
        if (Test-LabelvionHealth -Url $Url) {
            return
        }
        Start-Sleep -Milliseconds 250
    }
    throw "Labelvion did not become ready at $Url. Check the logs in .run."
}

$lock = Enter-LabelvionRunLock
try {
    $running = $false
    foreach ($record in @(Read-LabelvionProcesses)) {
        if (Get-LabelvionProcess $record) {
            $running = $true
            break
        }
    }
    $targetUrl = if ($Production) { 'http://127.0.0.1:8000' } else { 'http://127.0.0.1:5173' }
    if ($running) {
        if ($OpenBrowser -and (Test-LabelvionHealth -Url $targetUrl)) {
            Write-Output "Labelvion is already running at $targetUrl"
            Start-Process $targetUrl
            return
        }
        throw 'Labelvion is already running. Use scripts/stop.ps1 first.'
    }
    if (!(Test-Path -LiteralPath $python -PathType Leaf)) {
        throw 'Labelvion is not installed yet. Run Install-Labelvion.cmd first, then launch Labelvion from the Desktop/Start Menu shortcut or the installed folder.'
    }
    if ($Production) {
        if (!(Test-Path -LiteralPath (Join-Path $frontend 'dist\index.html') -PathType Leaf)) {
            throw 'Build the frontend before starting production mode.'
        }
    } else {
        if (!$NodeExecutable) {
            $localNode = Join-Path $root '.tools\node-v24.24.0-win-x64\node.exe'
            $NodeExecutable = if (Test-Path -LiteralPath $localNode) { $localNode } else { 'node.exe' }
        }
        $NodeExecutable = (Get-Command $NodeExecutable -CommandType Application).Source
        if ((& $NodeExecutable --version) -notmatch '^v24\.') {
            throw 'Development mode requires Node.js 24. Use the project-local runtime or pass -NodeExecutable.'
        }
        if (!(Test-Path -LiteralPath (Join-Path $frontend 'node_modules\vite\bin\vite.js') -PathType Leaf)) {
            throw 'Install the locked frontend dependencies with npm ci first.'
        }
        Assert-PortAvailable 5173
    }
    Assert-PortAvailable 8000

    $records = [Collections.Generic.List[object]]::new()
    try {
        $backendUrl = 'http://127.0.0.1:8000'
        $stopFile = "stop-$([guid]::NewGuid().ToString('N')).signal"
        $backendProcess = Start-LabelvionProcess -Name 'backend' -Executable $python -Directory $backend `
            -StopFile $stopFile -Arguments @('-m', 'labelvion.serve', "../.run/$stopFile")
        Wait-LabelvionHealth -Url $backendUrl -Process $backendProcess

        $appUrl = $backendUrl
        if (!$Production) {
            $appUrl = 'http://127.0.0.1:5173'
            $frontendProcess = Start-LabelvionProcess -Name 'frontend' -Executable $NodeExecutable -Directory $frontend `
                -Arguments @('node_modules/vite/bin/vite.js')
            Wait-LabelvionHealth -Url $appUrl -Process $frontendProcess
        }
        Write-Output "Labelvion is ready at $appUrl"
        if ($OpenBrowser) {
            Start-Process $appUrl
        }
    } catch {
        Stop-LabelvionProcesses -Records $records.ToArray()
        throw
    }
} finally {
    $lock.Dispose()
}
