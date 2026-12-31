<#
.SYNOPSIS
    Start NOZVI Studio from one console window.

.DESCRIPTION
    Called by start-nozvi.bat. Starts the backend API, media worker, OmniVoice server, vina-tts
    server, optional 3-stem sidecar and the Vite frontend as hidden processes, writes their output to logs\,
    opens the browser once the frontend answers and keeps watching them.

    This window owns every service it starts (Windows Job Object, kill-on-close): closing the
    window or pressing Q stops them all. Services already running (port or process in use) are
    left alone and are not stopped.

    -Check only reports what would start. Compatible with Windows PowerShell 5.1 and 7+.
#>
[CmdletBinding()]
param(
    [switch]$Check,
    [switch]$NoBrowser
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$LogDir = Join-Path $RepoRoot "logs"
$VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$FrontendUrl = "http://localhost:5173/"

function Write-Line([string]$Tag, [string]$Message, [string]$Color = "Gray") {
    Write-Host ("[" + $Tag + "] ") -ForegroundColor $Color -NoNewline
    Write-Host $Message
}

function Test-PortListening([int]$Port) {
    $listeners = [System.Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners()
    return [bool]($listeners | Where-Object { $_.Port -eq $Port } | Select-Object -First 1)
}

function Wait-Port([int]$Port, [int]$TimeoutSec) {
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    while ((Get-Date) -lt $deadline) {
        if (Test-PortListening $Port) { return $true }
        Start-Sleep -Milliseconds 500
    }
    return $false
}

function Test-WorkerRunning {
    $found = Get-CimInstance Win32_Process -Filter "Name LIKE 'python%'" |
        Where-Object { $_.CommandLine -like "*backend.app.worker*" } |
        Select-Object -First 1
    return [bool]$found
}

function Enable-KillChildrenOnExit {
    # Every process started after this call joins a job that Windows kills when this
    # PowerShell process ends, so closing the window leaves nothing running in the background.
    if (-not ("NozviJob" -as [type])) {
        Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public static class NozviJob {
    [StructLayout(LayoutKind.Sequential)]
    struct BasicLimit {
        public long PerProcessUserTimeLimit; public long PerJobUserTimeLimit; public uint LimitFlags;
        public UIntPtr MinimumWorkingSetSize; public UIntPtr MaximumWorkingSetSize;
        public uint ActiveProcessLimit; public UIntPtr Affinity; public uint PriorityClass; public uint SchedulingClass;
    }
    [StructLayout(LayoutKind.Sequential)]
    struct IoCounters { public ulong R1, R2, R3, R4, R5, R6; }
    [StructLayout(LayoutKind.Sequential)]
    struct ExtendedLimit {
        public BasicLimit Basic; public IoCounters Io;
        public UIntPtr ProcessMemoryLimit; public UIntPtr JobMemoryLimit;
        public UIntPtr PeakProcessMemoryUsed; public UIntPtr PeakJobMemoryUsed;
    }
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] static extern IntPtr CreateJobObject(IntPtr attrs, string name);
    [DllImport("kernel32.dll")] static extern bool SetInformationJobObject(IntPtr job, int infoClass, ref ExtendedLimit info, uint size);
    [DllImport("kernel32.dll")] static extern bool AssignProcessToJobObject(IntPtr job, IntPtr process);
    [DllImport("kernel32.dll")] static extern IntPtr GetCurrentProcess();
    static IntPtr handle = IntPtr.Zero;
    public static bool KillChildrenOnExit() {
        if (handle != IntPtr.Zero) return true;
        handle = CreateJobObject(IntPtr.Zero, null);
        if (handle == IntPtr.Zero) return false;
        ExtendedLimit info = new ExtendedLimit();
        info.Basic.LimitFlags = 0x2000; // JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if (!SetInformationJobObject(handle, 9, ref info, (uint)Marshal.SizeOf(typeof(ExtendedLimit)))) return false;
        return AssignProcessToJobObject(handle, GetCurrentProcess());
    }
}
"@
    }
    return [NozviJob]::KillChildrenOnExit()
}

function Start-HiddenService([string]$Name, [string]$CommandLine) {
    # cmd /c keeps stdout and stderr in one log file; the window stays hidden.
    New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
    $log = Join-Path $LogDir ($Name + ".log")
    if (Test-Path -LiteralPath $log) { Move-Item -LiteralPath $log -Destination (Join-Path $LogDir ($Name + ".prev.log")) -Force }
    $inner = $CommandLine + " > `"" + $log + "`" 2>&1"
    $proc = Start-Process -FilePath "cmd.exe" -ArgumentList @("/d", "/s", "/c", "`"" + $inner + "`"") `
        -WorkingDirectory $RepoRoot -WindowStyle Hidden -PassThru
    return [pscustomobject]@{ Name = $Name; Process = $proc; Log = $log; Reported = $false }
}

function Show-LogTail([string]$Log, [int]$Lines = 15) {
    if (Test-Path -LiteralPath $Log) {
        Get-Content -LiteralPath $Log -Tail $Lines -Encoding UTF8 | ForEach-Object { Write-Host ("    " + $_) -ForegroundColor DarkGray }
    }
}

# ---------------------------------------------------------------------------
# Prerequisites
# ---------------------------------------------------------------------------
$portableNode = Join-Path $RepoRoot ".runtime\node"
if (Test-Path -LiteralPath (Join-Path $portableNode "node.exe")) { $env:PATH = $portableNode + ";" + $env:PATH }

$missing = @()
if (-not (Test-Path -LiteralPath $VenvPython)) { $missing += ".venv (thu vien Python)" }
if (-not (Test-Path -LiteralPath (Join-Path $RepoRoot "node_modules\.bin\vite.cmd"))) { $missing += "node_modules (goi giao dien)" }
$npm = Get-Command npm.cmd -ErrorAction SilentlyContinue
if ($null -eq $npm) { $missing += "Node.js (npm.cmd)" }
if ($missing.Count -gt 0) {
    Write-Line "LOI" ("May chua cai du: " + ($missing -join ", ") + ".") Red
    Write-Line "LOI" "Bam dup setup-nozvi.bat de cai dat tu dong." Red
    exit 1
}
$envFile = Join-Path $RepoRoot ".env"
if (-not (Test-Path -LiteralPath $envFile)) {
    Write-Line "LOI" "Khong tim thay file .env. Xin file .env tu quan tri vien va chep vao thu muc nay. Xem SETUP.md." Red
    exit 1
}

# ---------------------------------------------------------------------------
# Service plan
# ---------------------------------------------------------------------------
$py = "`"" + $VenvPython + "`""
$services = New-Object System.Collections.Generic.List[object]
$services.Add([pscustomobject]@{
    Name = "backend"; Label = "Backend API (8000)"; Port = 8000; Enabled = $true
    Command = $py + " -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --reload --reload-dir backend/app"
})
$services.Add([pscustomobject]@{
    Name = "worker"; Label = "Media Worker"; Port = 0; Enabled = $true
    Command = $py + " -u -m backend.app.worker"
})
& $VenvPython -c "import importlib.util, sys; sys.exit(0 if importlib.util.find_spec('omnivoice') else 1)" 2>$null
$services.Add([pscustomobject]@{
    Name = "omnivoice"; Label = "OmniVoice (8880)"; Port = 8880; Enabled = ($LASTEXITCODE -eq 0)
    Command = $py + " -u scripts\omnivoice_server.py --host 127.0.0.1 --port 8880 --preload"
})
$vinaExe = Join-Path $RepoRoot "tools\vina-tts\vina-tts.exe"
$vinaHome = Join-Path $RepoRoot "models\vina"
$services.Add([pscustomobject]@{
    Name = "vina"; Label = "vina-tts (8088)"; Port = 8088
    Enabled = (Test-Path -LiteralPath $vinaExe) -and (Test-Path -LiteralPath (Join-Path $vinaHome "langs.vina"))
    Command = "set `"VINA_HOME=" + $vinaHome + "`"&& `"" + $vinaExe + "`" serve --host 127.0.0.1 --port 8088"
})
$sep3Python = $py
$gpuAudio = Join-Path $RepoRoot ".venv-gpu-audio\Scripts\python.exe"
if (Test-Path -LiteralPath $gpuAudio) { $sep3Python = "`"" + $gpuAudio + "`"" }
$services.Add([pscustomobject]@{
    Name = "sep3"; Label = "Tach nhac 3-stem (8882)"; Port = 8882
    Enabled = [bool](Select-String -LiteralPath $envFile -Pattern "^AUDIO_SEP3_API_URL=.+" -Quiet)
    Command = $sep3Python + " -m uvicorn scripts.audio_sep3_server:app --host 127.0.0.1 --port 8882"
})
$services.Add([pscustomobject]@{
    Name = "frontend"; Label = "Giao dien (5173)"; Port = 5173; Enabled = $true
    Command = "`"" + $npm.Source + "`" run dev"
})

Write-Host "============================================================"
Write-Host "  NOZVI Studio"
Write-Host ("  Thu muc: " + $RepoRoot)
Write-Host "============================================================"

# Without this the backend would fail in its hidden log and the browser would open an empty page.
Push-Location -LiteralPath $RepoRoot
try { & $VenvPython -m backend.app.worker --check-database } finally { Pop-Location }
if ($LASTEXITCODE -eq 3) {
    Write-Line "LOI" "May nay dang ket noi co so du lieu cu. App chua duoc mo." Red
    Write-Line "LOI" "Cap nhat file .env theo SETUP.md, muc 'Chuyen may sang co so du lieu moi', roi mo lai." Red
    exit 1
}
if ($LASTEXITCODE -eq 4) {
    Write-Line "LOI" "Co so du lieu chua duoc nang cap cho phien ban nay. App chua duoc mo." Red
    Write-Line "LOI" "Hay bao quan tri vien, roi mo lai sau khi nang cap." Red
    exit 1
}

if (-not $Check) {
    if (-not (Enable-KillChildrenOnExit)) {
        Write-Line "CANH BAO" "Khong gan duoc tien trinh vao cua so nay. Dong cua so se khong tat cac dich vu." Yellow
    }
}

$started = New-Object System.Collections.Generic.List[object]
foreach ($svc in $services) {
    if (-not $svc.Enabled) {
        if ($svc.Name -eq "omnivoice") { Write-Line "BO QUA" "OmniVoice chua duoc cai." DarkGray }
        if ($svc.Name -eq "vina") { Write-Line "BO QUA" "vina-tts chua duoc cai. Mo setup-nozvi.bat de cai phan con thieu." DarkGray }
        continue
    }
    $busy = if ($svc.Port -gt 0) { Test-PortListening $svc.Port } else { Test-WorkerRunning }
    if ($busy) {
        Write-Line "BO QUA" ($svc.Label + ": dang chay san (khong do cua so nay quan ly).") DarkGray
        continue
    }
    if ($Check) {
        Write-Line "CHECK" ($svc.Label + ": san sang khoi dong.") Cyan
        continue
    }
    Write-Line "KHOI DONG" $svc.Label Cyan
    $started.Add((Start-HiddenService $svc.Name $svc.Command))
    if ($svc.Name -eq "backend") {
        if (-not (Wait-Port 8000 60)) { Write-Line "CANH BAO" "Backend chua mo cong 8000 sau 60 giay. Xem logs\backend.log." Yellow }
    }
}

if ($Check) { exit 0 }

if (Wait-Port 5173 90) {
    Write-Line "OK" ("Giao dien: " + $FrontendUrl) Green
    if (-not $NoBrowser) {
        # explorer hands the URL to the desktop shell, so the browser is not part of this window's job.
        Start-Process -FilePath "explorer.exe" -ArgumentList $FrontendUrl
    }
} else {
    Write-Line "CANH BAO" "Giao dien chua san sang sau 90 giay. Xem logs\frontend.log." Yellow
}

Write-Host ""
Write-Host ("  Log cua tung dich vu: " + $LogDir)
Write-Host "  Nhan Q hoac dong cua so nay de tat cac dich vu do cua so nay mo."
Write-Host ""

if ($started.Count -eq 0) {
    Write-Line "THONG TIN" "Khong co dich vu nao do cua so nay mo. Cua so co the dong." DarkGray
    exit 0
}

while ($true) {
    foreach ($item in $started) {
        if (-not $item.Reported -and $item.Process.HasExited) {
            $item.Reported = $true
            Write-Line "LOI" ($item.Name + " da dung (ma thoat " + $item.Process.ExitCode + "). Cuoi log:") Red
            Show-LogTail $item.Log
        }
    }
    $quit = $false
    try {
        if ([Console]::KeyAvailable) { $quit = ([Console]::ReadKey($true).Key -eq [ConsoleKey]::Q) }
    } catch {
        # No interactive keyboard (input redirected): only closing the window stops the services.
    }
    if ($quit) {
        Write-Line "TAT" "Dang tat cac dich vu..." Yellow
        break
    }
    Start-Sleep -Milliseconds 500
}
exit 0
