[CmdletBinding()]
param(
    [string]$OutputDir = ''
)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.IO.Compression.FileSystem

$root = Split-Path $PSScriptRoot -Parent
if (-not $OutputDir) {
    $OutputDir = Join-Path $root 'dist-package'
}
$distIndex = Join-Path $root 'frontend\dist\index.html'
if (!(Test-Path -LiteralPath $distIndex -PathType Leaf)) {
    throw 'Build the frontend (npm.cmd --prefix frontend run build) before packaging.'
}

New-Item -ItemType Directory -Path $OutputDir -Force | Out-Null
$stage = Join-Path $OutputDir 'Labelvion-windows-x64'
$zipPath = Join-Path $OutputDir 'Labelvion-windows-x64.zip'

if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage -Recurse -Force }
if (Test-Path -LiteralPath $zipPath) { Remove-Item -LiteralPath $zipPath -Force }
New-Item -ItemType Directory -Path $stage -Force | Out-Null

foreach ($folder in @('backend\labelvion', 'backend\requirements', 'frontend\dist', 'scripts')) {
    $src = Join-Path $root $folder
    $dst = Join-Path $stage $folder
    New-Item -ItemType Directory -Path (Split-Path $dst -Parent) -Force | Out-Null
    Copy-Item -LiteralPath $src -Destination $dst -Recurse -Force
}

Get-ChildItem -LiteralPath $stage -Recurse -Directory | Where-Object { $_.Name -eq '__pycache__' } | Remove-Item -Recurse -Force
Get-ChildItem -LiteralPath $stage -Recurse -File | Where-Object { $_.Extension -in '.pyc', '.pyo' } | Remove-Item -Force

foreach ($file in @(
    'backend\pyproject.toml',
    'Labelvion.cmd',
    'Stop-Labelvion.cmd',
    'Install-Labelvion.cmd',
    'Install-AI-Runtime.cmd',
    'OpenLabel.cmd',
    'Stop-OpenLabel.cmd',
    'Install-OpenLabel.cmd',
    'LICENSE',
    'THIRD_PARTY_NOTICES.md',
    'README.md',
    'README.tr.md',
    'CONTRIBUTING.md',
    'SECURITY.md',
    'CHANGELOG.md',
    'docs\USAGE.tr.md',
    'docs\AI_GUIDE.md',
    'docs\AI_GUIDE.tr.md',
    'docs\AI_MANIFEST_SCHEMA.md',
    'docs\AI_ADAPTER_DEVELOPMENT.md',
    'docs\MANUAL_ACCEPTANCE_TEST.tr.md',
    'docs\RELEASE_NOTES_v1.0.0-beta.1.md',
    'docs\screenshots\image-editor.png',
    'docs\screenshots\model-manager.png'
)) {
    $srcFile = Join-Path $root $file
    if (Test-Path -LiteralPath $srcFile -PathType Leaf) {
        $dstFile = Join-Path $stage $file
        New-Item -ItemType Directory -Path (Split-Path $dstFile -Parent) -Force | Out-Null
        Copy-Item -LiteralPath $srcFile -Destination $dstFile -Force
    }
}

[IO.Compression.ZipFile]::CreateFromDirectory($stage, $zipPath, [IO.Compression.CompressionLevel]::Optimal, $true)
$hash = (Get-FileHash -LiteralPath $zipPath -Algorithm SHA256).Hash
Write-Output "Created $zipPath"
Write-Output "SHA256: $hash"
