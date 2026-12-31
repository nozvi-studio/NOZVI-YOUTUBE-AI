<#
.SYNOPSIS
    Install the pinned vina-tts voice server for NOZVI Studio. Called by install.ps1.

.DESCRIPTION
    The author publishes no program for Windows, so it is compiled here from a pinned commit.
    A Rust compiler is downloaded for this only, into a temporary folder that is removed
    afterwards. PATH, the registry and the Start menu are not touched.
    The models (about 215 MB) are checked against their SHA-256. Whatever is already in place
    is skipped, so the script can be run again. With -Check nothing is installed: exit code 0
    means that everything is in place.
#>
param(
    [string]$BinDir = "",
    [string]$ModelDir = "",
    [switch]$Check
)

$ErrorActionPreference = "Stop"
# Windows PowerShell downloads many times slower while it draws a progress bar.
$ProgressPreference = "SilentlyContinue"
$RepoRoot = Split-Path $PSScriptRoot -Parent
if (-not $BinDir) { $BinDir = Join-Path $RepoRoot "tools\vina-tts" }
if (-not $ModelDir) { $ModelDir = Join-Path $RepoRoot "models\vina" }

$VinaVersion = "0.3.0"
$VinaCommit = "890c27e5a7708ca351f7a25cb807f01b26b4406f"
$VinaRepo = "https://github.com/musknguyen-dev/vina-tts"
$RustVersion = "1.89.0"
$RustHost = "x86_64-pc-windows-gnu"
$LangsSha256 = "faf9fb91b234fea37101a5ddd5e867c15270f9e1b25518b44df46ea53964f6e8"

$Exe = Join-Path $BinDir "vina-tts.exe"
$CommitFile = Join-Path $BinDir "commit.txt"

function Stop-Install([string]$Message) {
    Write-Host ("[LOI] " + $Message) -ForegroundColor Red
    exit 1
}

# Native programs report progress on stderr, which must not count as a failure here.
function Invoke-Program([string]$File, [string[]]$Arguments, [string]$What) {
    $before = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try { & $File @Arguments | Out-Host } finally { $ErrorActionPreference = $before }
    if ($LASTEXITCODE -ne 0) { Stop-Install ($What + " that bai (ma " + $LASTEXITCODE + ").") }
}

function Test-Langs {
    $file = Join-Path $ModelDir "langs.vina"
    (Test-Path -LiteralPath $file) -and ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -eq $LangsSha256)
}

if (-not [Environment]::Is64BitOperatingSystem) { Stop-Install "vina-tts can Windows 64-bit." }

# ---------------------------------------------------------------------------
# 1. Program
# ---------------------------------------------------------------------------
$built = (Test-Path -LiteralPath $Exe) -and (Test-Path -LiteralPath $CommitFile) -and
    ((Get-Content -LiteralPath $CommitFile -TotalCount 1) -eq $VinaCommit)
$hasBase = (Test-Path -LiteralPath (Join-Path $ModelDir "speech.vina")) -and (Test-Path -LiteralPath (Join-Path $ModelDir "clone.vina"))
if ($Check) {
    if ($built -and $hasBase -and (Test-Langs)) { exit 0 }
    exit 1
}
if ($built) {
    Write-Host ("[OK] vina-tts " + $VinaVersion + " da co, bo qua.")
} else {
    # A short path: many build tools stop at 260 characters.
    $tmp = Join-Path ([IO.Path]::GetTempPath()) ("vina-" + [Guid]::NewGuid().ToString("N").Substring(0, 6))
    $names = "RUSTUP_HOME", "CARGO_HOME", "RUSTUP_INIT_SKIP_PATH_CHECK", "RUSTUP_TOOLCHAIN", "CARGO_TARGET_DIR", "CARGO_BUILD_JOBS",
        "CARGO_PROFILE_RELEASE_LTO", "CARGO_PROFILE_RELEASE_CODEGEN_UNITS"
    $saved = @{}
    foreach ($n in $names) { $saved[$n] = [Environment]::GetEnvironmentVariable($n) }
    New-Item -ItemType Directory -Path $tmp | Out-Null
    try {
        Write-Host ("[...] Tai Rust " + $RustVersion + " (chi dung de dung chuong trinh, xong se xoa)")
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
        $env:RUSTUP_HOME = Join-Path $tmp "rustup"
        $env:CARGO_HOME = Join-Path $tmp "cargo"
        $env:RUSTUP_INIT_SKIP_PATH_CHECK = "yes"
        $env:RUSTUP_TOOLCHAIN = $null
        $url = "https://static.rust-lang.org/rustup/dist/" + $RustHost + "/rustup-init.exe"
        $setup = Join-Path $tmp "rustup-init.exe"
        Invoke-WebRequest -Uri $url -OutFile $setup -UseBasicParsing
        $published = (Invoke-WebRequest -Uri ($url + ".sha256") -UseBasicParsing).Content
        if ($published -is [byte[]]) { $published = [Text.Encoding]::ASCII.GetString($published) }
        $expected = $published.Trim().Split(" ")[0]
        if ((Get-FileHash -LiteralPath $setup -Algorithm SHA256).Hash -ne $expected) { Stop-Install "File tai ve cua Rust bi hong." }
        Invoke-Program $setup @("-y", "-q", "--no-modify-path", "--profile", "minimal", "--default-host", $RustHost,
            "--default-toolchain", $RustVersion, "-c", "rust-mingw") "Tai Rust"

        Write-Host ("[...] Dung vina-tts " + $VinaVersion + " tren may nay (vai phut)")
        $env:CARGO_TARGET_DIR = Join-Path $tmp "target"
        # One compiler for each free GB of memory: more of them can use up a machine that is in use.
        $freeGb = [math]::Floor((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1MB)
        $env:CARGO_BUILD_JOBS = [string][math]::Max(1, [math]::Min([Environment]::ProcessorCount, $freeGb))
        # As fast when it speaks as the author's release settings, and much quicker to compile.
        $env:CARGO_PROFILE_RELEASE_LTO = "off"
        $env:CARGO_PROFILE_RELEASE_CODEGEN_UNITS = "16"
        Invoke-Program (Join-Path $env:CARGO_HOME "bin\cargo.exe") @("install", "--quiet", "--locked", "--no-track",
            "--root", (Join-Path $tmp "new"), "--git", $VinaRepo, "--rev", $VinaCommit, "vina-tts") "Dung vina-tts"
        New-Item -ItemType Directory -Force -Path $BinDir | Out-Null
        Copy-Item -LiteralPath (Join-Path $tmp "new\bin\vina-tts.exe") -Destination $Exe -Force
        Set-Content -LiteralPath $CommitFile -Value $VinaCommit -Encoding ASCII
    } finally {
        foreach ($n in $names) { [Environment]::SetEnvironmentVariable($n, $saved[$n]) }
        Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
    }
    Write-Host ("[OK] Da dung vina-tts " + $VinaVersion)
}

# ---------------------------------------------------------------------------
# 2. Models. The server does not start without the Vietnamese one, which the app never uses.
# ---------------------------------------------------------------------------
New-Item -ItemType Directory -Force -Path $ModelDir | Out-Null
$homeBefore = $env:VINA_HOME
$env:VINA_HOME = $ModelDir
try {
    if (-not $hasBase) {
        Write-Host "[...] Tai model nen (130 MB)"
        Invoke-Program $Exe @("pull") "Tai model nen"
    }
    if (-not (Test-Langs)) {
        Write-Host "[...] Tai model 30 thu tieng (85 MB)"
        Remove-Item -LiteralPath (Join-Path $ModelDir "langs.vina") -Force -ErrorAction SilentlyContinue
        Invoke-Program $Exe @("languages", "add", "speech") "Tai model 30 thu tieng"
        if (-not (Test-Langs)) { Stop-Install "Model 30 thu tieng tai ve bi sai ma kiem tra." }
    }
} finally {
    $env:VINA_HOME = $homeBefore
}
Write-Host "[OK] vina-tts da san sang."
exit 0
