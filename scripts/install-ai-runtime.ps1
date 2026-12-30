[CmdletBinding()]
param(
    [switch]$Yes,
    [string]$InstallDir = ''
)

$ErrorActionPreference = 'Stop'

$root = Split-Path $PSScriptRoot -Parent
$candidates = @()
if ($InstallDir) { $candidates += $InstallDir }
if ($env:LABELVION_INSTALL_DIR) { $candidates += $env:LABELVION_INSTALL_DIR }
$candidates += $root
if ($env:LOCALAPPDATA) {
    $candidates += (Join-Path $env:LOCALAPPDATA 'Labelvion\app')
    $candidates += (Join-Path $env:LOCALAPPDATA 'OpenLabel\app')
}

$targetRoot = $null
foreach ($candidate in $candidates) {
    if (-not $candidate) { continue }
    $full = [IO.Path]::GetFullPath($candidate).TrimEnd('\')
    $py = Join-Path $full '.venv\Scripts\python.exe'
    $req = Join-Path $full 'backend\requirements\ai-windows-x64.txt'
    if ((Test-Path -LiteralPath $py -PathType Leaf) -and (Test-Path -LiteralPath $req -PathType Leaf)) {
        $targetRoot = $full
        break
    }
}

if (-not $targetRoot) {
    throw 'Labelvion is not installed yet. Run Install-Labelvion.cmd first, then run Install-AI-Runtime.cmd.'
}

$python = Join-Path $targetRoot '.venv\Scripts\python.exe'
$requirements = Join-Path $targetRoot 'backend\requirements\ai-windows-x64.txt'

Write-Output 'Labelvion Optional Local AI Runtime Setup (ONNX Runtime CPU)'
Write-Output "  Target environment: $targetRoot\.venv"
Write-Output "  Requirements file:  $requirements"
Write-Output ''
Write-Output 'Packages to install (internet access required during installation):'
Get-Content -LiteralPath $requirements | Where-Object { $_ -and ($_ -notmatch '^\s*#') } | ForEach-Object {
    Write-Output "  - $_"
}
Write-Output ''
Write-Output 'Note: Core image and text labeling works without installing this optional runtime.'

if (-not $Yes) {
    $answer = Read-Host 'Install optional ONNX Runtime packages now? [Y/N]'
    if ($answer -notin @('Y', 'y', 'E', 'e', 'Yes', 'yes', 'Evet', 'evet')) {
        Write-Output 'Installation canceled by user. No packages were downloaded.'
        exit 1
    }
}

Write-Output 'Installing optional AI runtime packages...'
& $python -m pip install --only-binary=:all: -r $requirements
if ($LASTEXITCODE -ne 0) {
    throw 'Failed to install optional AI runtime packages.'
}

Write-Output 'Verifying installed runtime and execution providers...'
& $python -c "import onnxruntime as ort; print('onnxruntime:', ort.__version__); print('providers:', ort.get_available_providers())"
if ($LASTEXITCODE -ne 0) {
    throw 'ONNX Runtime verification failed.'
}

& $python -m pip check
if ($LASTEXITCODE -ne 0) {
    throw 'pip check reported broken requirements after AI runtime installation.'
}

Write-Output ''
Write-Output 'Optional AI Runtime is ready! Restart Labelvion to enable local inference.'
