[CmdletBinding()]
param(
    [switch]$RuntimeOnly,
    [string]$ToolsSource
)

$ErrorActionPreference = 'Stop'
$runningOnWindows = ($PSVersionTable.PSVersion.Major -lt 6) -or $IsWindows
if (-not $runningOnWindows -or $env:PROCESSOR_ARCHITECTURE -ne 'AMD64') {
    throw 'This setup script requires Windows x64.'
}

Add-Type -AssemblyName System.IO.Compression.FileSystem

$root = Split-Path $PSScriptRoot -Parent
$toolsDirectory = Join-Path $root '.tools'
$pythonDirectory = Join-Path $toolsDirectory 'python-3.13.17'
$basePython = Join-Path $pythonDirectory 'tools\python.exe'
$venvPython = Join-Path $root '.venv\Scripts\python.exe'
$sqliteDll = Join-Path $pythonDirectory 'tools\DLLs\sqlite3.dll'
$dllHash = '1F6993A4EB45403B6BF7145A1F08193634AEA21B69B84EE8CE5CE2861E7AC94D'
$sourceId = '2026-12-07 14:18:39 c63252be05c68d554991a6c822b67595ea358916c16f2c27d1c611000e56a985'
$verify = "import sqlite3, sys; assert sys.version_info[:3] == (3, 13, 17); assert sqlite3.connect(':memory:').execute('SELECT sqlite_source_id()').fetchone()[0] == sys.argv[1]"
$iwrParams = if ($PSVersionTable.PSVersion.Major -lt 6) { @{ UseBasicParsing = $true } } else { @{} }
New-Item -ItemType Directory -Path $toolsDirectory -Force | Out-Null

function Get-ArchiveFile {
    param([string]$FileName, [string]$Url, [string]$Destination)

    if ($ToolsSource) {
        $localCandidate = Join-Path $ToolsSource $FileName
        if (Test-Path -LiteralPath $localCandidate -PathType Leaf) {
            Copy-Item -LiteralPath $localCandidate -Destination $Destination -Force
            return
        }
    }
    Invoke-WebRequest -Uri $Url -OutFile $Destination @iwrParams
}

if (!(Test-Path -LiteralPath $basePython -PathType Leaf)) {
    $package = Join-Path $toolsDirectory 'python.3.13.17.nupkg'
    if (!(Test-Path -LiteralPath $package -PathType Leaf)) {
        Get-ArchiveFile -FileName 'python.3.13.17.nupkg' `
            -Url 'https://api.nuget.org/v3-flatcontainer/python/3.13.17/python.3.13.17.nupkg' `
            -Destination $package
    }
    if ((Get-FileHash -LiteralPath $package -Algorithm SHA256).Hash -ne 'DCE409744B088F94C6E37BA41F8100C384C27E029E843237364C602D30D475E5') {
        throw 'The Python NuGet archive checksum did not match.'
    }
    [IO.Compression.ZipFile]::ExtractToDirectory($package, $pythonDirectory)
}

if (!(Test-Path -LiteralPath $sqliteDll -PathType Leaf) -or (Get-FileHash -LiteralPath $sqliteDll -Algorithm SHA256).Hash -ne $dllHash) {
    $archive = Join-Path $toolsDirectory 'sqlite-dll-win-x64-3550000.zip'
    if (!(Test-Path -LiteralPath $archive -PathType Leaf)) {
        Get-ArchiveFile -FileName 'sqlite-dll-win-x64-3550000.zip' `
            -Url 'https://www.sqlite.org/2026/sqlite-dll-win-x64-3550000.zip' `
            -Destination $archive
    }
    $check = "import hashlib, pathlib, sys; assert hashlib.sha3_256(pathlib.Path(sys.argv[1]).read_bytes()).hexdigest() == '5f7a30b2c16df8173222e9f2d32713ee894c0b8bc71e378d5880043ed3820a14'"
    & $basePython -c $check $archive
    if ($LASTEXITCODE) { throw 'The SQLite archive checksum did not match.' }
    $bundle = [IO.Compression.ZipFile]::OpenRead($archive)
    try {
        [IO.Compression.ZipFileExtensions]::ExtractToFile($bundle.GetEntry('sqlite3.dll'), $sqliteDll, $true)
    } finally {
        $bundle.Dispose()
    }
    if ((Get-FileHash -LiteralPath $sqliteDll -Algorithm SHA256).Hash -ne $dllHash) {
        throw 'The extracted SQLite DLL checksum did not match.'
    }
}

& $basePython -c $verify $sourceId
if ($LASTEXITCODE) { throw 'The project-local Python runtime did not load the expected SQLite DLL.' }
if (!(Test-Path -LiteralPath $venvPython -PathType Leaf)) {
    & $basePython -m venv (Join-Path $root '.venv')
    if ($LASTEXITCODE) { throw 'Could not create the project virtual environment.' }
}
& $venvPython -c $verify $sourceId
if ($LASTEXITCODE) { throw 'The existing .venv uses a different runtime. Preserve it under another name before running setup again.' }

$reqFile = if ($RuntimeOnly) { 'backend\requirements\windows-x64.txt' } else { 'backend\requirements\dev-windows-x64.txt' }
& $venvPython -m pip install --only-binary=:all: -r (Join-Path $root $reqFile)
if ($LASTEXITCODE) { throw 'Could not install the locked Python dependencies.' }
& $venvPython -m pip check
if ($LASTEXITCODE) { throw 'The Python dependencies are inconsistent.' }
Write-Output "OpenLabel Python is ready with SQLite 3.55.0 ($sourceId)."
