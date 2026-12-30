[CmdletBinding()]
param(
    [switch]$Yes,
    [switch]$CheckOnly,
    [string]$InstallDir = ''
)

$ErrorActionPreference = 'Stop'

function Test-VcRedistX64Installed {
    $keys = @(
        'HKLM:\SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64',
        'HKLM:\SOFTWARE\WOW6432Node\Microsoft\VisualStudio\14.0\VC\Runtimes\x64'
    )
    foreach ($key in $keys) {
        if (Test-Path -LiteralPath $key) {
            try {
                $props = Get-ItemProperty -LiteralPath $key -ErrorAction Stop
                if (($props.Installed -eq 1) -and ([int]$props.Major -ge 14)) {
                    return $true
                }
            } catch {
                # Continue checking fallback key
            }
        }
    }
    return $false
}

function Install-VcRedistX64Official {
    param([switch]$SkipPrompt)

    $officialUrl = 'https://aka.ms/vs/17/release/vc_redist.x64.exe'
    Write-Output ''
    Write-Output 'Microsoft Visual C++ Redistributable 2015-2022 (x64) is missing.'
    Write-Output 'ONNX Runtime requires it on clean Windows installations to avoid DLL load errors.'
    Write-Output 'Turkce: ONNX Runtime icin Microsoft Visual C++ Redistributable (x64) gereklidir.'
    Write-Output "Official source: $officialUrl"

    if (-not $SkipPrompt) {
        $consent = Read-Host 'Download and install the official Microsoft VC++ Redistributable x64 now? [Y/N]'
        if ($consent -notin @('Y', 'y', 'E', 'e', 'Yes', 'yes', 'Evet', 'evet')) {
            throw 'VC++ Redistributable installation canceled by user. ONNX Runtime may fail with DLL load failed.'
        }
    }

    $tempExe = Join-Path ([IO.Path]::GetTempPath()) ("vc_redist.x64." + [guid]::NewGuid().ToString('N').Substring(0, 8) + '.exe')
    try {
        Write-Output 'Downloading official Microsoft Visual C++ Redistributable (x64)...'
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 -bor [Net.SecurityProtocolType]::Tls13
        Invoke-WebRequest -Uri $officialUrl -OutFile $tempExe -UseBasicParsing -TimeoutSec 120

        Write-Output 'Verifying Authenticode digital signature...'
        $sig = Get-AuthenticodeSignature -LiteralPath $tempExe
        if ($sig.Status -ne 'Valid') {
            throw "Digital signature check failed (Status=$($sig.Status)). Aborting installation for security."
        }
        $subject = if ($sig.SignerCertificate) { $sig.SignerCertificate.Subject } else { '' }
        if ($subject -notmatch 'CN=Microsoft Corporation') {
            throw "Unexpected signer certificate ($subject). Aborting installation for security."
        }
        Write-Output "Signature verified: Valid ($subject)"

        Write-Output 'Running Microsoft VC++ Redistributable installer (UAC prompt may appear)...'
        $proc = Start-Process -FilePath $tempExe -ArgumentList @('/install', '/passive', '/norestart') -Wait -PassThru
        # 0 = success, 3010 = success (restart recommended), 1638 = newer version already installed
        if ($proc.ExitCode -notin @(0, 3010, 1638)) {
            throw "Microsoft VC++ Redistributable installer exited with code $($proc.ExitCode)."
        }
        if ($proc.ExitCode -eq 3010) {
            Write-Output 'VC++ Redistributable installed (a Windows restart is recommended if DLL errors persist).'
        } else {
            Write-Output 'VC++ Redistributable x64 is installed.'
        }
    } finally {
        if (Test-Path -LiteralPath $tempExe) {
            Remove-Item -LiteralPath $tempExe -Force -ErrorAction SilentlyContinue
        }
    }
}

$vcInstalled = Test-VcRedistX64Installed
if ($CheckOnly) {
    Write-Output "VC_REDIST_X64_INSTALLED=$vcInstalled"
    exit 0
}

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
Write-Output "  VC++ Redist x64:    $(if ($vcInstalled) { 'Installed' } else { 'Missing (will prompt)' })"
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

if (-not $vcInstalled) {
    Install-VcRedistX64Official -SkipPrompt:$Yes
}

Write-Output 'Installing optional AI runtime packages...'
& $python -m pip install --only-binary=:all: -r $requirements
if ($LASTEXITCODE -ne 0) {
    throw 'Failed to install optional AI runtime packages.'
}

Write-Output 'Verifying installed runtime and execution providers...'
$verifyOut = & $python -c "import onnxruntime as ort; print('onnxruntime:', ort.__version__); print('providers:', ort.get_available_providers())" 2>&1
if ($LASTEXITCODE -ne 0) {
    $verifyText = ($verifyOut -join ' ')
    Write-Output $verifyText
    if ($verifyText -match 'DLL load failed|onnxruntime_pybind11_state') {
        throw 'ONNX Runtime DLL failed to load. Install Microsoft Visual C++ Redistributable 2015-2022 (x64) from https://aka.ms/vs/17/release/vc_redist.x64.exe and restart Windows if needed. (Turkce: ONNX Runtime DLL yuklenemedi; Microsoft Visual C++ Redistributable x64 kurup tekrar deneyin.)'
    }
    throw 'ONNX Runtime verification failed.'
}
Write-Output $verifyOut

& $python -m pip check
if ($LASTEXITCODE -ne 0) {
    throw 'pip check reported broken requirements after AI runtime installation.'
}

Write-Output ''
Write-Output 'Optional AI Runtime is ready! Restart Labelvion to enable local inference.'
