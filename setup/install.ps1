<#
.SYNOPSIS
    One-click install of everything NOZVI Studio needs on a fresh Windows machine.

.DESCRIPTION
    Called by setup-nozvi.bat. Safe to run again: finished parts are skipped.
    1. Node.js: uses Node >= 22 from PATH, otherwise downloads a pinned portable build into
       .runtime\node (SHA-256 verified).
    2. Python: setup\bootstrap.ps1 (isolated CPython, .venv, backend + OCR requirements, fonts).
       With an NVIDIA GPU it also installs CUDA PyTorch, OmniVoice, the GPU ONNX Runtime
       and the pinned OmniVoice voice model (models\omnivoice, checked with SHA-256).
    3. Frontend packages: npm ci from package-lock.json.
    4. FFmpeg: scripts\setup_ffmpeg.py into tools\ffmpeg.
    5. Checks that .env exists (it holds secrets and is never in git).
    6. With .env present: downloads the Faster-Whisper model named in .env (skipped when cached).
    Every run also checks the installed Python packages against the requirement files and
    reinstalls the Python step when something is missing or has the wrong version.
    Exit code 0: ready to start. 2: everything installed but .env is missing. 1: failed.

    Optional -Sep3: also installs the 3-stem audio separator (music, dialogue, effects) into its own
    .venv-gpu-audio (PyTorch CUDA, several GB). Needs an NVIDIA GPU with a supported driver; without
    one it is skipped with a warning. Once .env exists it also downloads the separation models and adds
    AUDIO_SEP3_API_URL=http://127.0.0.1:8882 to .env when that line is missing.

    Compatible with Windows PowerShell 5.1 and PowerShell 7+.

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File setup\install.ps1 -Sep3
#>
[CmdletBinding()]
param(
    [switch]$Force,
    [switch]$CpuOnly,
    [switch]$Sep3
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

$NodeVersion = "26.15.0"
# From https://nodejs.org/dist/v26.15.0/SHASUMS256.txt (node-v26.15.0-win-x64.zip, checked 2026-12-17).
$NodeSha256 = "879421a4c4fc4c77a55c8e12ac1e1dadb3c4d4a52292d89d86a853468ba97f53"
$NodeMinMajor = 22
$TorchVersion = "2.11.0"
$TorchIndexUrl = "https://download.pytorch.org/whl/cu128"
# CUDA 12.8 (PyTorch cu128 wheels) needs NVIDIA driver 570.65 or newer on Windows (CUDA 12.8 release notes).
$MinNvidiaDriver = [System.Version]"570.65"
$MinFreeGbFresh = 20
$MinFreeGbFreshCpu = 10
$MinFreeGbUpdate = 5
$MinFreeGbSep3 = 8
# OmniVoice voice model (pinned in scripts\fetch_models.py), about 3.3 GB on disk.
$MinFreeGbOmniModel = 4
# vina-tts: a temporary Rust compiler while it is built, about 0.3 GB afterwards.
$MinFreeGbVina = 3

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$RuntimeRoot = Join-Path $RepoRoot ".runtime"
$NodeDir = Join-Path $RuntimeRoot "node"
$Downloads = Join-Path $RuntimeRoot "downloads"
$StampPath = Join-Path $RuntimeRoot "setup-state.json"
$VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$Sep3Python = Join-Path $RepoRoot ".venv-gpu-audio\Scripts\python.exe"
$SetupChecks = Join-Path $RepoRoot "scripts\setup_checks.py"
$Sep3ApiUrl = "http://127.0.0.1:8882"

function Write-Step([string]$Message) { Write-Host ("[NOZVI] " + $Message) -ForegroundColor Cyan }
function Write-Ok([string]$Message) { Write-Host ("[OK] " + $Message) -ForegroundColor Green }
function Write-Warn2([string]$Message) { Write-Host ("[CANH BAO] " + $Message) -ForegroundColor Yellow }
function Stop-Setup([string]$Message) {
    Write-Host ("[LOI] " + $Message) -ForegroundColor Red
    exit 1
}
function Get-Sha256([string]$Path) {
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}
function Invoke-Native([string]$Exe, [string[]]$Arguments, [string]$What) {
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { Stop-Setup ($What + " that bai (exit " + $LASTEXITCODE + ").") }
}
function Get-InputHash([string[]]$RelativePaths) {
    $parts = foreach ($rel in $RelativePaths) {
        $path = Join-Path $RepoRoot $rel
        if (Test-Path -LiteralPath $path) { $rel + "=" + (Get-Sha256 $path) } else { $rel + "=missing" }
    }
    $bytes = [System.Text.Encoding]::UTF8.GetBytes(($parts -join "`n"))
    $sha = [System.Security.Cryptography.SHA256]::Create()
    return ([System.BitConverter]::ToString($sha.ComputeHash($bytes)) -replace "-", "").ToLowerInvariant()
}

$state = @{}
if ((Test-Path -LiteralPath $StampPath) -and -not $Force) {
    $loaded = Get-Content -LiteralPath $StampPath -Raw | ConvertFrom-Json
    foreach ($p in $loaded.PSObject.Properties) { $state[$p.Name] = $p.Value }
}
function Save-State {
    New-Item -ItemType Directory -Force -Path $RuntimeRoot | Out-Null
    ($state | ConvertTo-Json) | Set-Content -LiteralPath $StampPath -Encoding UTF8
}

Write-Host "============================================================"
Write-Host "  NOZVI Studio - Cai dat lan dau"
Write-Host ("  Thu muc: " + $RepoRoot)
Write-Host "  Lan dau can mang Internet, tai khoang vai GB, mat 10-30 phut."
Write-Host "============================================================"

# ---------------------------------------------------------------------------
# 0. GPU and pre-install checks
# ---------------------------------------------------------------------------
$hasNvidia = $false
if (-not $CpuOnly) {
    $smi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
    if ($null -ne $smi) {
        # Capture all output first: piping into Select-Object -First stops nvidia-smi early (exit -1).
        $gpuRows = @(& $smi.Source --query-gpu=name,driver_version --format=csv,noheader 2>$null)
        if ($LASTEXITCODE -eq 0 -and $gpuRows.Count -gt 0 -and $gpuRows[0]) {
            $cols = ([string]$gpuRows[0]).Split(",")
            $gpuName = $cols[0].Trim()
            $driverText = if ($cols.Count -gt 1) { $cols[1].Trim() } else { "" }
            $driver = $null
            if (-not [System.Version]::TryParse($driverText, [ref]$driver) -or $driver -lt $MinNvidiaDriver) {
                Write-Warn2 ("Card NVIDIA " + $gpuName + " co driver " + $driverText + ", can tu " + $MinNvidiaDriver + " tro len cho CUDA 12.8.")
                Write-Warn2 "Se cai ban CPU. Cap nhat driver NVIDIA roi bam dup lai setup-nozvi.bat de chuyen sang ban GPU."
            } else {
                $hasNvidia = $true
                Write-Ok ("Card NVIDIA: " + $gpuName + ", driver " + $driverText + ". Se cai ban GPU (OCR, OmniVoice).")
            }
        }
    }
}
if (-not $hasNvidia) {
    Write-Warn2 "Cai ban CPU: OCR chay bang CPU, khong cai OmniVoice (giong doc dung vina-tts, hoac Gemini neu co khoa)."
}

# Which steps still have to download something.
$pyInputs = @(
    "setup\bootstrap.ps1", "backend\requirements.txt", "requirements-ocr.txt",
    "backend\requirements-omnivoice.txt", "requirements-onnx-gpu.txt"
)
$pyKey = (Get-InputHash $pyInputs) + "|gpu=" + $hasNvidia
$npmKey = Get-InputHash @("package-lock.json")
$venvExists = Test-Path -LiteralPath $VenvPython
$needPython = -not ($venvExists -and ($state["python"] -eq $pyKey))
$needNpm = -not ((Test-Path -LiteralPath (Join-Path $RepoRoot "node_modules\.bin\vite.cmd")) -and ($state["npm"] -eq $npmKey))
$hasSystemNode = $false
$sysNode = Get-Command node.exe -ErrorAction SilentlyContinue
if ($null -ne $sysNode) {
    $sysVersion = (& $sysNode.Source --version 2>$null)
    if ($sysVersion -match "^v(\d+)\." -and [int]$Matches[1] -ge $NodeMinMajor) { $hasSystemNode = $true }
}
$needNode = (-not $hasSystemNode) -and -not ((Test-Path -LiteralPath (Join-Path $NodeDir "node.exe")) -and ($state["node"] -eq $NodeVersion))
$hasFfmpeg = (Test-Path -LiteralPath (Join-Path $RepoRoot "tools\ffmpeg\ffmpeg.exe")) -or
    ($null -ne (Get-Command ffmpeg -ErrorAction SilentlyContinue))
$needFfmpeg = -not $hasFfmpeg
# OmniVoice voice model: only GPU installs run OmniVoice. The key changes when the pin changes.
$modelsKey = Get-InputHash @("scripts\fetch_models.py")
$hasOmniModel = Test-Path -LiteralPath (Join-Path $RepoRoot "models\omnivoice\config.json")
$needModels = $hasNvidia -and -not ($hasOmniModel -and ($state["models"] -eq $modelsKey))

# vina-tts voice server: runs on the CPU, so every machine gets it.
$vinaScript = Join-Path $PSScriptRoot "install-vina.ps1"
& powershell -NoProfile -ExecutionPolicy Bypass -File $vinaScript -Check | Out-Null
$needVina = $LASTEXITCODE -ne 0

# Optional 3-stem audio separator: only with -Sep3 and a supported NVIDIA GPU.
$sep3Key = Get-InputHash @("setup\bootstrap.ps1", "requirements-sep3.txt")
$sep3Venv = Test-Path -LiteralPath $Sep3Python
$wantSep3 = [bool]$Sep3 -and $hasNvidia
$needSep3 = $wantSep3 -and -not ($sep3Venv -and ($state["sep3"] -eq $sep3Key))
if ($Sep3 -and -not $hasNvidia) {
    Write-Warn2 "Tach am 3 lop (-Sep3) can card NVIDIA va driver dat yeu cau, bo qua phan nay."
}

# Installed packages can go missing without any requirement file changing (manual installs, a
# removed package): compare them with the requirement files every run, no network needed.
function Test-Requirements([string]$Python, [string[]]$RelativeFiles) {
    $files = @($RelativeFiles | ForEach-Object { Join-Path $RepoRoot $_ })
    # Out-Host: without it the printed lines would become part of the return value.
    & $Python $SetupChecks requirements @files | Out-Host
    return ($LASTEXITCODE -eq 0)
}
if ($venvExists -and -not $needPython) {
    $mainReqs = @("backend\requirements.txt", "requirements-ocr.txt")
    if ($hasNvidia) { $mainReqs += @("backend\requirements-omnivoice.txt", "requirements-onnx-gpu.txt") }
    if (-not (Test-Requirements $VenvPython $mainReqs)) {
        Write-Warn2 "Thu vien Python thieu hoac sai phien ban, se cai bo sung."
        $needPython = $true
    }
}
if ($sep3Venv -and -not $needSep3) {
    if (-not (Test-Requirements $Sep3Python @("requirements-sep3.txt"))) {
        if ($wantSep3) {
            Write-Warn2 "Tach am 3 lop thieu thu vien, se cai bo sung."
            $needSep3 = $true
        } else {
            Write-Warn2 "Tach am 3 lop thieu thu vien. Chay lai setup voi -Sep3 de cai bo sung."
        }
    }
}

# Disk space.
$requiredGb = 0
if ($needPython -and -not $venvExists) { $requiredGb = if ($hasNvidia) { $MinFreeGbFresh } else { $MinFreeGbFreshCpu } }
elseif ($needPython -or $needNpm -or $needNode -or $needFfmpeg) { $requiredGb = $MinFreeGbUpdate }
if ($needSep3 -and -not $sep3Venv) { $requiredGb += $MinFreeGbSep3 }
elseif ($needSep3 -and $requiredGb -lt $MinFreeGbUpdate) { $requiredGb = $MinFreeGbUpdate }
if ($needModels -and -not $hasOmniModel) { $requiredGb += $MinFreeGbOmniModel }
if ($requiredGb -gt 0) {
    $drive = Get-PSDrive -Name ($RepoRoot.Substring(0, 1))
    $freeGb = [math]::Floor($drive.Free / 1GB)
    if ($freeGb -lt $requiredGb) {
        Stop-Setup ("O " + $drive.Name + ": con " + $freeGb + " GB trong, can it nhat " + $requiredGb + " GB. Don bot o dia roi chay lai.")
    }
    Write-Ok ("O " + $drive.Name + ": con " + $freeGb + " GB trong (can " + $requiredGb + " GB).")
}

# Network: only the sites the remaining steps download from.
$hosts = New-Object System.Collections.Generic.List[string]
if ($needNode) { $hosts.Add("https://nodejs.org/dist/") }
if ($needPython) {
    $hosts.Add("https://www.nuget.org/api/v2/"); $hosts.Add("https://pypi.org/simple/"); $hosts.Add("https://files.pythonhosted.org/")
    if ($hasNvidia) { $hosts.Add($TorchIndexUrl + "/") }
}
# A fresh machine always downloads the Whisper model after .env is in place.
if (-not $venvExists -and -not $hosts.Contains("https://huggingface.co/")) { $hosts.Add("https://huggingface.co/") }
if ($needSep3) {
    foreach ($h in @("https://www.nuget.org/api/v2/", "https://pypi.org/simple/", "https://files.pythonhosted.org/", ($TorchIndexUrl + "/"))) {
        if (-not $hosts.Contains($h)) { $hosts.Add($h) }
    }
}
if ($needNpm) { $hosts.Add("https://registry.npmjs.org/") }
if ($needFfmpeg) { $hosts.Add("https://www.gyan.dev/ffmpeg/builds/") }
if ($needModels) { $hosts.Add("https://huggingface.co/") }
function Test-Site([string]$Url) {
    try {
        Invoke-WebRequest -Uri $Url -Method Head -UseBasicParsing -TimeoutSec 20 | Out-Null
        return $true
    } catch {
        # Any HTTP answer (even 403/404) proves the site is reachable; only network errors count.
        $resp = $null
        if ($_.Exception.PSObject.Properties.Name -contains "Response") { $resp = $_.Exception.Response }
        return ($null -ne $resp)
    }
}
if ($hosts.Count -gt 0) {
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    $unreachable = @()
    foreach ($url in $hosts) {
        if (-not (Test-Site $url)) { $unreachable += $url }
    }
    if ($unreachable.Count -gt 0) {
        Stop-Setup ("Khong ket noi duoc: " + ($unreachable -join ", ") + ". Kiem tra mang, proxy hoac tuong lua roi chay lai.")
    }
    Write-Ok ("Mang on: ket noi duoc " + $hosts.Count + " trang can tai.")
} elseif (-not $needVina) {
    Write-Ok "Moi phan da cai, khong can tai them."
}

# The app works without vina-tts: what it lacks is only a warning, never a reason to stop.
$vinaProblem = ""
if ($needVina) {
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    $repoDrive = $RepoRoot.Substring(0, 1)
    $tempDrive = [System.IO.Path]::GetTempPath().Substring(0, 1)
    foreach ($name in (@($repoDrive, $tempDrive) | Select-Object -Unique)) {
        $needGb = $MinFreeGbVina
        if ($name -eq $repoDrive) { $needGb += $requiredGb }
        $volume = Get-PSDrive -Name $name -ErrorAction SilentlyContinue
        if ($null -ne $volume -and ($volume.Free / 1GB) -lt $needGb) { $vinaProblem = "o " + $name + ": can trong it nhat " + $needGb + " GB" }
    }
    if (-not $vinaProblem) {
        foreach ($url in @("https://static.rust-lang.org/", "https://github.com/", "https://index.crates.io/config.json")) {
            if (-not (Test-Site $url)) { $vinaProblem = "khong ket noi duoc " + $url; break }
        }
    }
}

# ---------------------------------------------------------------------------
# 1. Node.js
# ---------------------------------------------------------------------------
$npmCmd = $null
$systemNode = Get-Command node.exe -ErrorAction SilentlyContinue
if ($null -ne $systemNode) {
    $major = 0
    $versionText = (& $systemNode.Source --version 2>$null)
    if ($versionText -match "^v(\d+)\.") { $major = [int]$Matches[1] }
    $systemNpm = Join-Path (Split-Path $systemNode.Source -Parent) "npm.cmd"
    if ($major -ge $NodeMinMajor -and (Test-Path -LiteralPath $systemNpm)) {
        $npmCmd = $systemNpm
        Write-Ok ("Dung Node.js co san: " + $versionText)
    }
}
if ($null -eq $npmCmd) {
    $nodeExe = Join-Path $NodeDir "node.exe"
    $nodeReady = (Test-Path -LiteralPath $nodeExe) -and ($state["node"] -eq $NodeVersion)
    if (-not $nodeReady) {
        New-Item -ItemType Directory -Force -Path $Downloads | Out-Null
        $zipName = "node-v" + $NodeVersion + "-win-x64.zip"
        $zipPath = Join-Path $Downloads $zipName
        if (-not ((Test-Path -LiteralPath $zipPath) -and ((Get-Sha256 $zipPath) -eq $NodeSha256))) {
            [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
            $url = "https://nodejs.org/dist/v" + $NodeVersion + "/" + $zipName
            Write-Step ("Dang tai Node.js " + $NodeVersion)
            Invoke-WebRequest -Uri $url -OutFile ($zipPath + ".part") -UseBasicParsing
            $actual = Get-Sha256 ($zipPath + ".part")
            if ($actual -ne $NodeSha256) {
                Remove-Item -LiteralPath ($zipPath + ".part") -Force
                Stop-Setup ("Checksum Node.js khong khop. Can " + $NodeSha256 + ", nhan " + $actual)
            }
            Move-Item -LiteralPath ($zipPath + ".part") -Destination $zipPath -Force
        }
        $extract = Join-Path $Downloads "node-extract"
        if (Test-Path -LiteralPath $extract) { Remove-Item -LiteralPath $extract -Recurse -Force }
        Expand-Archive -LiteralPath $zipPath -DestinationPath $extract -Force
        if (Test-Path -LiteralPath $NodeDir) { Remove-Item -LiteralPath $NodeDir -Recurse -Force }
        Move-Item -LiteralPath (Join-Path $extract ("node-v" + $NodeVersion + "-win-x64")) -Destination $NodeDir
        Remove-Item -LiteralPath $extract -Recurse -Force
        $state["node"] = $NodeVersion
        Save-State
        Write-Ok ("Da cai Node.js " + $NodeVersion + " vao " + $NodeDir)
    } else {
        Write-Ok ("Node.js portable da san sang: " + $NodeDir)
    }
    $npmCmd = Join-Path $NodeDir "npm.cmd"
}
$env:PATH = (Split-Path $npmCmd -Parent) + ";" + $env:PATH

# ---------------------------------------------------------------------------
# 2. Python + backend packages ($pyKey is computed in the pre-install checks)
# ---------------------------------------------------------------------------
$bootstrap = Join-Path $PSScriptRoot "bootstrap.ps1"
if (-not $needPython) {
    Write-Ok "Python va thu vien da cai, bo qua."
} else {
    Write-Step "Cai Python va thu vien backend"
    & $bootstrap -Extras @("ocr")
    if ($LASTEXITCODE -ne 0) { Stop-Setup "Cai Python that bai." }
    if ($hasNvidia) {
        Write-Step ("Cai PyTorch " + $TorchVersion + " ban CUDA (khoang 3 GB)")
        Invoke-Native $VenvPython @(
            "-m", "pip", "--disable-pip-version-check", "install",
            ("torch==" + $TorchVersion), ("torchaudio==" + $TorchVersion), "--index-url", $TorchIndexUrl
        ) "Cai PyTorch CUDA"
        Write-Step "Cai OmniVoice va ONNX Runtime GPU"
        & $bootstrap -Extras @("ocr", "omnivoice", "onnx-gpu") -SkipFonts
        if ($LASTEXITCODE -ne 0) { Stop-Setup "Cai goi GPU that bai." }
    }
    $state["python"] = $pyKey
    Save-State
}

# ---------------------------------------------------------------------------
# 2b. OmniVoice voice model ($needModels is computed in the pre-install checks)
# ---------------------------------------------------------------------------
if ($hasNvidia) {
    if (-not $needModels) {
        Write-Ok "Model giong doc OmniVoice da co, bo qua."
    } else {
        Write-Step "Tai model giong doc OmniVoice (khoang 3,3 GB) va kiem tra ma SHA-256"
        Invoke-Native $VenvPython @((Join-Path $RepoRoot "scripts\fetch_models.py"), "omnivoice") "Tai model OmniVoice"
        $state["models"] = $modelsKey
        Save-State
    }
}

# ---------------------------------------------------------------------------
# 2b-2. vina-tts voice server ($needVina is computed in the pre-install checks)
# ---------------------------------------------------------------------------
if (-not $needVina) {
    Write-Ok "vina-tts da co, bo qua."
} elseif ($vinaProblem) {
    Write-Warn2 ("Chua cai duoc vina-tts: " + $vinaProblem + ". App van chay. Mo lai setup-nozvi.bat de thu lai.")
} else {
    Write-Step "Cai vina-tts (dung chuong trinh tren may nay va tai khoang 215 MB)"
    & powershell -NoProfile -ExecutionPolicy Bypass -File $vinaScript | Out-Host
    # The app works without it, so a failure here must not stop the rest of the setup.
    if ($LASTEXITCODE -ne 0) { Write-Warn2 "Chua cai duoc vina-tts. App van chay. Mo lai setup-nozvi.bat de thu lai." }
}

# ---------------------------------------------------------------------------
# 2c. Optional 3-stem audio separator in its own venv ($sep3Key computed in the pre-install checks)
# ---------------------------------------------------------------------------
if ($wantSep3) {
    if (-not $needSep3) {
        Write-Ok "Tach am 3 lop da cai (.venv-gpu-audio), bo qua."
    } else {
        Write-Step "Cai tach am 3 lop vao .venv-gpu-audio (PyTorch CUDA, vai GB)"
        & $bootstrap -VenvDir ".venv-gpu-audio" -Extras @("sep3") -NoBackendRequirements -SkipFonts
        if ($LASTEXITCODE -ne 0) { Stop-Setup "Cai tach am 3 lop that bai." }
        & $Sep3Python -c "import torch, audio_separator.separator; assert torch.cuda.is_available()"
        if ($LASTEXITCODE -ne 0) {
            Stop-Setup "Tach am 3 lop da cai nhung khong dung duoc GPU (torch khong thay CUDA hoac thieu thu vien). Kiem tra driver NVIDIA roi chay lai voi -Sep3."
        }
        $state["sep3"] = $sep3Key
        Save-State
        Write-Ok "Da cai tach am 3 lop."
    }
}

# ---------------------------------------------------------------------------
# 3. Frontend packages ($npmKey is computed in the pre-install checks)
# ---------------------------------------------------------------------------
$vite = Join-Path $RepoRoot "node_modules\.bin\vite.cmd"
if ((Test-Path -LiteralPath $vite) -and ($state["npm"] -eq $npmKey)) {
    Write-Ok "Goi giao dien da cai, bo qua."
} else {
    Write-Step "Cai goi giao dien (npm ci)"
    Push-Location $RepoRoot
    & $npmCmd ci --no-audit --no-fund
    $npmExit = $LASTEXITCODE
    Pop-Location
    if ($npmExit -ne 0) { Stop-Setup "npm ci that bai." }
    $state["npm"] = $npmKey
    Save-State
}

# ---------------------------------------------------------------------------
# 4. FFmpeg
# ---------------------------------------------------------------------------
if ((Test-Path -LiteralPath (Join-Path $RepoRoot "tools\ffmpeg\ffmpeg.exe")) -and
    (Test-Path -LiteralPath (Join-Path $RepoRoot "tools\ffmpeg\ffprobe.exe"))) {
    Write-Ok "FFmpeg da co trong tools\ffmpeg."
} else {
    Write-Step "Cai FFmpeg vao tools\ffmpeg"
    Invoke-Native $VenvPython @((Join-Path $RepoRoot "scripts\setup_ffmpeg.py")) "Cai FFmpeg"
}

# ---------------------------------------------------------------------------
# 5. .env
# ---------------------------------------------------------------------------
Write-Host ""
if (-not (Test-Path -LiteralPath (Join-Path $RepoRoot ".env"))) {
    Write-Host "============================================================" -ForegroundColor Yellow
    Write-Host "  DA CAI XONG, CON THIEU FILE .env" -ForegroundColor Yellow
    Write-Host "  File .env chua khoa bi mat nen khong co tren GitHub." -ForegroundColor Yellow
    Write-Host "  Xin file .env tu quan tri vien, chep vao:" -ForegroundColor Yellow
    Write-Host ("    " + (Join-Path $RepoRoot ".env")) -ForegroundColor Yellow
    Write-Host "  roi bam dup lai setup-nozvi.bat (hoac start-nozvi.bat)." -ForegroundColor Yellow
    Write-Host "============================================================" -ForegroundColor Yellow
    exit 2
}
Write-Ok "Da co file .env."

# ---------------------------------------------------------------------------
# 6. Models that depend on .env (download root and model name), then enable 3-stem
# ---------------------------------------------------------------------------
# Relative paths in .env are resolved from the repo root, as when the app runs.
Push-Location $RepoRoot
try {
    Write-Step "Kiem tra model Whisper (tai neu chua co, khoang 1,6 GB)"
    Invoke-Native $VenvPython @("scripts\fetch_models.py", "whisper") "Tai model Whisper"
    if ($wantSep3 -and (Test-Path -LiteralPath $Sep3Python)) {
        Write-Step "Kiem tra model tach 3 lop (tai neu chua co, khoang 1 GB)"
        Invoke-Native $Sep3Python @("-m", "scripts.audio_sep3_server", "--prefetch") "Tai model tach 3 lop"
        Invoke-Native $VenvPython @($SetupChecks, "env-line", (Join-Path $RepoRoot ".env"), "AUDIO_SEP3_API_URL", $Sep3ApiUrl) "Bat tach 3 lop trong .env"
    }
} finally {
    Pop-Location
}
Write-Ok "Cai dat hoan tat."
exit 0
