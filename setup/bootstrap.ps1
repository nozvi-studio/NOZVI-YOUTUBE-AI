<#
.SYNOPSIS
    Bootstrap an isolated Python runtime + virtualenv for NOZVI Studio on Windows.

.DESCRIPTION
    1. Downloads the official CPython NuGet package (full interpreter with venv + ensurepip, no
       installer, no registry entries, no PATH changes) into .runtime\, verifying its SHA-256
       before extraction.
    2. Creates the project virtualenv from that interpreter (default: .venv).
    3. Installs backend requirements (plus optional extras). When a hash-pinned lock file
       (<requirements>.lock.txt) exists, pip runs with --require-hashes.
    4. Downloads/verifies bundled subtitle fonts via scripts\fetch_fonts.py (SHA-256 pinned).
    5. Writes setup\bootstrap-manifest.json with the verified versions and checksums.

    Compatible with Windows PowerShell 5.1 and PowerShell 7+.

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File setup\bootstrap.ps1
    powershell -NoProfile -ExecutionPolicy Bypass -File setup\bootstrap.ps1 -Extras ocr,diarization
    powershell -NoProfile -ExecutionPolicy Bypass -File setup\bootstrap.ps1 -Extras ocr,onnx-gpu   # NVIDIA, CUDA 12.x
    powershell -NoProfile -ExecutionPolicy Bypass -File setup\bootstrap.ps1 -VenvDir .venv-gpu-audio -Extras sep3 -NoBackendRequirements
    powershell -NoProfile -ExecutionPolicy Bypass -File setup\bootstrap.ps1 -VenvDir .venv-gpu-inpaint -Extras inpaint -NoBackendRequirements
#>
[CmdletBinding()]
param(
    [string]$PythonVersion = "3.12.10",
    [string]$PythonSha256 = "",
    [string]$RuntimeDir = "",
    [string]$VenvDir = ".venv",
    [ValidateSet("ocr", "diarization", "omnivoice", "sep3", "inpaint", "gender", "onnx-gpu")]
    [string[]]$Extras = @(),
    [switch]$NoBackendRequirements,
    [switch]$SkipFonts,
    [switch]$RecreateVenv,
    [switch]$Offline,
    [string]$PackageCache = ""
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

# Pinned SHA-256 of https://www.nuget.org/api/v2/package/python/<version> (verified 2026-12-14).
$KnownPythonHashes = @{
    "3.12.10" = "0eb85c2dfccccf1b17352de4c397f69194035b7d37149eacc16f1147d93de3b8"
}

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
if (-not $RuntimeDir) { $RuntimeDir = Join-Path $RepoRoot (".runtime\python-" + $PythonVersion) }
if (-not [System.IO.Path]::IsPathRooted($RuntimeDir)) { $RuntimeDir = Join-Path $RepoRoot $RuntimeDir }
if (-not [System.IO.Path]::IsPathRooted($VenvDir)) { $VenvDir = Join-Path $RepoRoot $VenvDir }
if (-not $PackageCache) { $PackageCache = Join-Path $RepoRoot ".runtime\downloads" }

function Write-Step([string]$Message) { Write-Host ("[NOZVI] " + $Message) -ForegroundColor Cyan }
function Write-Ok([string]$Message) { Write-Host ("[OK] " + $Message) -ForegroundColor Green }
function Write-Warn2([string]$Message) { Write-Host ("[CANH BAO] " + $Message) -ForegroundColor Yellow }
function Stop-Bootstrap([string]$Message) {
    Write-Host ("[LOI] " + $Message) -ForegroundColor Red
    exit 1
}

function Get-Sha256([string]$Path) {
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Invoke-Native([string]$Exe, [string[]]$Arguments, [string]$What) {
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { Stop-Bootstrap ($What + " that bai (exit " + $LASTEXITCODE + ").") }
}

function Save-VerifiedFile([string]$Url, [string]$Destination, [string]$ExpectedSha256) {
    $expected = $ExpectedSha256.ToLowerInvariant()
    if (Test-Path -LiteralPath $Destination) {
        if ((Get-Sha256 $Destination) -eq $expected) {
            Write-Ok ("Dung lai ban tai da xac minh: " + (Split-Path $Destination -Leaf))
            return
        }
        Write-Warn2 "Ban tai cu sai checksum, tai lai."
        Remove-Item -LiteralPath $Destination -Force
    }
    if ($Offline) { Stop-Bootstrap ("Che do -Offline nhung chua co file " + $Destination) }

    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    $partial = $Destination + ".part"
    Write-Step ("Dang tai " + $Url)
    Invoke-WebRequest -Uri $Url -OutFile $partial -UseBasicParsing
    $actual = Get-Sha256 $partial
    if ($actual -ne $expected) {
        Remove-Item -LiteralPath $partial -Force
        Stop-Bootstrap ("Checksum khong khop cho " + $Url + "`n  can: " + $expected + "`n  nhan: " + $actual)
    }
    Move-Item -LiteralPath $partial -Destination $Destination -Force
    Write-Ok ("Checksum SHA-256 hop le: " + $actual)
}

# ---------------------------------------------------------------------------
# 1. Isolated CPython runtime
# ---------------------------------------------------------------------------
if (-not $PythonSha256) {
    if ($KnownPythonHashes.ContainsKey($PythonVersion)) {
        $PythonSha256 = $KnownPythonHashes[$PythonVersion]
    } else {
        Stop-Bootstrap ("Chua co checksum ghim cho Python " + $PythonVersion + ". Truyen -PythonSha256 <hash> de tiep tuc.")
    }
}

$RuntimePython = Join-Path $RuntimeDir "python.exe"
$RuntimeStamp = Join-Path $RuntimeDir ".nozvi-runtime.json"
$runtimeReady = $false
if ((Test-Path -LiteralPath $RuntimePython) -and (Test-Path -LiteralPath $RuntimeStamp)) {
    $stamp = Get-Content -LiteralPath $RuntimeStamp -Raw | ConvertFrom-Json
    if ($stamp.sha256 -eq $PythonSha256.ToLowerInvariant()) { $runtimeReady = $true }
}

if ($runtimeReady) {
    Write-Ok ("Python runtime da san sang: " + $RuntimeDir)
} else {
    New-Item -ItemType Directory -Force -Path $PackageCache | Out-Null
    $nupkg = Join-Path $PackageCache ("python." + $PythonVersion + ".nupkg")
    Save-VerifiedFile -Url ("https://www.nuget.org/api/v2/package/python/" + $PythonVersion) -Destination $nupkg -ExpectedSha256 $PythonSha256

    $extractDir = Join-Path $PackageCache ("python-" + $PythonVersion + "-extract")
    if (Test-Path -LiteralPath $extractDir) { Remove-Item -LiteralPath $extractDir -Recurse -Force }
    $zipCopy = Join-Path $PackageCache ("python." + $PythonVersion + ".zip")
    Copy-Item -LiteralPath $nupkg -Destination $zipCopy -Force
    Expand-Archive -LiteralPath $zipCopy -DestinationPath $extractDir -Force
    Remove-Item -LiteralPath $zipCopy -Force

    $toolsDir = Join-Path $extractDir "tools"
    if (-not (Test-Path -LiteralPath (Join-Path $toolsDir "python.exe"))) {
        Stop-Bootstrap "Goi Python khong co tools\python.exe."
    }
    if (Test-Path -LiteralPath $RuntimeDir) { Remove-Item -LiteralPath $RuntimeDir -Recurse -Force }
    New-Item -ItemType Directory -Force -Path (Split-Path $RuntimeDir -Parent) | Out-Null
    Move-Item -LiteralPath $toolsDir -Destination $RuntimeDir
    Remove-Item -LiteralPath $extractDir -Recurse -Force

    $stampData = [ordered]@{
        version = $PythonVersion
        sha256 = $PythonSha256.ToLowerInvariant()
        source = "nuget:python/" + $PythonVersion
        installedAt = (Get-Date).ToUniversalTime().ToString("o")
    }
    ($stampData | ConvertTo-Json) | Set-Content -LiteralPath $RuntimeStamp -Encoding UTF8
    Write-Ok ("Da cai Python " + $PythonVersion + " vao " + $RuntimeDir)
}

$reportedVersion = (& $RuntimePython -c "import platform; print(platform.python_version())").Trim()
if ($reportedVersion -ne $PythonVersion) {
    Stop-Bootstrap ("Python runtime bao phien ban " + $reportedVersion + ", mong doi " + $PythonVersion + ".")
}

# ---------------------------------------------------------------------------
# 2. Virtualenv
# ---------------------------------------------------------------------------
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
if ((Test-Path -LiteralPath $VenvDir) -and $RecreateVenv) {
    Write-Step ("Xoa venv cu: " + $VenvDir)
    Remove-Item -LiteralPath $VenvDir -Recurse -Force
}
if (Test-Path -LiteralPath $VenvPython) {
    $venvVersion = (& $VenvPython -c "import platform; print(platform.python_version())").Trim()
    if ($venvVersion -ne $PythonVersion) {
        Write-Warn2 ("Venv hien co dung Python " + $venvVersion + ". Chay lai voi -RecreateVenv de dung runtime " + $PythonVersion + ".")
    } else {
        Write-Ok ("Dung lai venv: " + $VenvDir)
    }
} else {
    Write-Step ("Tao venv: " + $VenvDir)
    Invoke-Native $RuntimePython @("-m", "venv", $VenvDir) "Tao venv"
}

$pipCommon = @("-m", "pip", "--disable-pip-version-check")
if ($Offline) { $pipCommon += @("--no-index") }
Invoke-Native $VenvPython ($pipCommon + @("install", "--upgrade", "pip")) "Nang cap pip"

# ---------------------------------------------------------------------------
# 3. Requirements (hash-checked when a lock file exists)
# ---------------------------------------------------------------------------
$requirementFiles = New-Object System.Collections.Generic.List[string]
if (-not $NoBackendRequirements) { $requirementFiles.Add("backend\requirements.txt") }
foreach ($extra in $Extras) {
    switch ($extra) {
        "ocr" { $requirementFiles.Add("requirements-ocr.txt") }
        "diarization" { $requirementFiles.Add("backend\requirements-diarization.txt") }
        "omnivoice" { $requirementFiles.Add("backend\requirements-omnivoice.txt") }
        "sep3" { $requirementFiles.Add("requirements-sep3.txt") }
        "inpaint" { $requirementFiles.Add("requirements-inpaint.txt") }
        "gender" { $requirementFiles.Add("requirements-gender.txt") }
    }
}

# Other packages depend on the CPU `onnxruntime`, so any pip run may reinstall it over the GPU
# build. Remember an existing GPU build and re-apply it last.
$installedPackages = (& $VenvPython ($pipCommon + @("list", "--format=freeze"))) -join "`n"
$useOnnxGpu = ($Extras -contains "onnx-gpu") -or ($installedPackages -match "(?m)^onnxruntime-gpu==")

$installedRequirements = @()
foreach ($rel in $requirementFiles) {
    $reqPath = Join-Path $RepoRoot $rel
    if (-not (Test-Path -LiteralPath $reqPath)) { Stop-Bootstrap ("Khong tim thay " + $rel) }
    $lockPath = [System.IO.Path]::ChangeExtension($reqPath, ".lock.txt")
    if (Test-Path -LiteralPath $lockPath) {
        Write-Step ("Cai dat co kiem tra hash: " + (Split-Path $lockPath -Leaf))
        Invoke-Native $VenvPython ($pipCommon + @("install", "--require-hashes", "-r", $lockPath)) ("Cai " + $rel)
        $installedRequirements += [ordered]@{ file = $rel; lock = (Split-Path $lockPath -Leaf); hashChecked = $true; sha256 = (Get-Sha256 $lockPath) }
    } else {
        Write-Warn2 ("Chua co file khoa hash cho " + $rel + ", pip chi kiem tra hash cua PyPI.")
        Invoke-Native $VenvPython ($pipCommon + @("install", "-r", $reqPath)) ("Cai " + $rel)
        $installedRequirements += [ordered]@{ file = $rel; lock = $null; hashChecked = $false; sha256 = (Get-Sha256 $reqPath) }
    }
}

if ($useOnnxGpu) {
    $rel = "requirements-onnx-gpu.txt"
    $reqPath = Join-Path $RepoRoot $rel
    # Both packages write to the same folder: remove both before installing the GPU build.
    Invoke-Native $VenvPython @("-m", "pip", "--disable-pip-version-check", "uninstall", "-y", "onnxruntime", "onnxruntime-gpu") "Go onnxruntime cu"
    Invoke-Native $VenvPython ($pipCommon + @("install", "--no-deps", "-r", $reqPath)) ("Cai " + $rel)
    $installedRequirements += [ordered]@{ file = $rel; lock = $null; hashChecked = $false; sha256 = (Get-Sha256 $reqPath) }
    Push-Location $RepoRoot
    & $VenvPython -c "import sys; from backend.app.shared.ort_runtime import cuda_ready; sys.exit(0 if cuda_ready() else 1)"
    $cudaExit = $LASTEXITCODE
    Pop-Location
    if ($cudaExit -eq 0) { Write-Ok "ONNX Runtime chay duoc tren CUDA." }
    else { Write-Warn2 "ONNX Runtime chua chay duoc tren CUDA, OCR va tach am se dung CPU. Can CUDA 12.x hoac PyTorch cu128." }
}

# ---------------------------------------------------------------------------
# 4. Fonts and external tools
# ---------------------------------------------------------------------------
if (-not $SkipFonts) {
    $fontArgs = @((Join-Path $RepoRoot "scripts\fetch_fonts.py"))
    if ($Offline) { $fontArgs += "--check" }
    Write-Step "Kiem tra font phu de (SHA-256)"
    Invoke-Native $VenvPython $fontArgs "Kiem tra font"
}

$ffmpeg = Get-Command ffmpeg -ErrorAction SilentlyContinue
if ($null -eq $ffmpeg) {
    Write-Warn2 "Khong tim thay ffmpeg trong PATH. Can ffmpeg de tach audio va xuat video."
} else {
    Write-Ok ("ffmpeg: " + $ffmpeg.Source)
}

if (-not $NoBackendRequirements) {
    Invoke-Native $VenvPython @("-c", "import fastapi, sqlalchemy, httpx; print('backend imports ok')") "Kiem tra import backend"
}

# ---------------------------------------------------------------------------
# 5. Manifest
# ---------------------------------------------------------------------------
$manifest = [ordered]@{
    generatedAt = (Get-Date).ToUniversalTime().ToString("o")
    python = [ordered]@{ version = $PythonVersion; sha256 = $PythonSha256.ToLowerInvariant(); runtimeDir = $RuntimeDir }
    venv = $VenvDir
    requirements = $installedRequirements
    extras = $Extras
}
$manifestPath = Join-Path $PSScriptRoot "bootstrap-manifest.json"
($manifest | ConvertTo-Json -Depth 5) | Set-Content -LiteralPath $manifestPath -Encoding UTF8
Write-Ok ("Hoan tat. Manifest: " + $manifestPath)
