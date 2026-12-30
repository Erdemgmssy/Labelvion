[CmdletBinding()]
param(
    [switch]$Production,
    [switch]$OpenBrowser,
    [string]$NodeExecutable
)

$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$runDirectory = Join-Path $root '.run'
$statePath = Join-Path $runDirectory 'processes.json'
$python = Join-Path $root '.venv\Scripts\python.exe'
$frontend = Join-Path $root 'frontend'
$backend = Join-Path $root 'backend'
. (Join-Path $PSScriptRoot 'process-state.ps1')

function Test-OpenLabelHealth {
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
        throw "OpenLabel cannot bind to 127.0.0.1:$Port. Check whether another process is using the port."
    } finally {
        $listener.Stop()
    }
}

function Start-OpenLabelProcess {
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

function Wait-OpenLabelHealth {
    param([string]$Url, [Diagnostics.Process]$Process)

    $timer = [Diagnostics.Stopwatch]::StartNew()
    while ($timer.Elapsed.TotalSeconds -lt 30 -and !$Process.HasExited) {
        if (Test-OpenLabelHealth -Url $Url) {
            return
        }
        Start-Sleep -Milliseconds 250
    }
    throw "OpenLabel did not become ready at $Url. Check the logs in .run."
}

$lock = Enter-OpenLabelRunLock
try {
    $running = $false
    foreach ($record in @(Read-OpenLabelProcesses)) {
        if (Get-OpenLabelProcess $record) {
            $running = $true
            break
        }
    }
    $targetUrl = if ($Production) { 'http://127.0.0.1:8000' } else { 'http://127.0.0.1:5173' }
    if ($running) {
        if ($OpenBrowser -and (Test-OpenLabelHealth -Url $targetUrl)) {
            Write-Output "OpenLabel is already running at $targetUrl"
            Start-Process $targetUrl
            return
        }
        throw 'OpenLabel is already running. Use scripts/stop.ps1 first.'
    }
    if (!(Test-Path -LiteralPath $python -PathType Leaf)) {
        throw 'Create the Python virtual environment and install the locked dependencies first.'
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
        $backendProcess = Start-OpenLabelProcess -Name 'backend' -Executable $python -Directory $backend `
            -StopFile $stopFile -Arguments @('-m', 'openlabel.serve', "../.run/$stopFile")
        Wait-OpenLabelHealth -Url $backendUrl -Process $backendProcess

        $appUrl = $backendUrl
        if (!$Production) {
            $appUrl = 'http://127.0.0.1:5173'
            $frontendProcess = Start-OpenLabelProcess -Name 'frontend' -Executable $NodeExecutable -Directory $frontend `
                -Arguments @('node_modules/vite/bin/vite.js')
            Wait-OpenLabelHealth -Url $appUrl -Process $frontendProcess
        }
        Write-Output "OpenLabel is ready at $appUrl"
        if ($OpenBrowser) {
            Start-Process $appUrl
        }
    } catch {
        Stop-OpenLabelProcesses -Records $records.ToArray()
        throw
    }
} finally {
    $lock.Dispose()
}
