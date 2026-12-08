<#
.SYNOPSIS
  Reel Recreator setup for Windows. Idempotent: safe to re-run.
.DESCRIPTION
  Checks uv, Python 3.11, ffmpeg, git, Node LTS and the NVIDIA driver; installs what's missing with winget
  (asks first unless -Yes); installs the pinned Python env (CUDA 12.8 PyTorch on NVIDIA machines), builds the web
  UI, prints the model download size, downloads every model into the local cache, and runs `reelforge doctor`.
  It never installs GPU drivers or the CUDA toolkit.
.PARAMETER Yes
  Don't prompt (system-wide installs and the model download are approved).
.PARAMETER WithInpaint
  Also install ProPainter's dependencies and weights (~0.5 GB, non-commercial licence).
.PARAMETER SkipModels
  Don't download model weights now (they download on first use).
#>
param([switch]$Yes, [switch]$WithInpaint, [switch]$SkipModels)
$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

function Say($msg) { Write-Host "==> $msg" -ForegroundColor Cyan }
function Has($cmd) { [bool](Get-Command $cmd -ErrorAction SilentlyContinue) }
function Confirm-Step($question) {
  if ($Yes) { return $true }
  $a = Read-Host "$question [y/N]"
  return $a -match '^(y|yes)$'
}
function Refresh-Path {
  $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
}
function Winget-Install($id, $label) {
  if (-not (Has winget)) { throw "winget is not available. Install '$label' manually, then re-run setup.ps1." }
  if (Confirm-Step "Install $label system-wide with winget ($id)? This changes PATH.") {
    winget install --id $id -e --accept-source-agreements --accept-package-agreements --silent
    Refresh-Path
  } else {
    throw "$label is required. Install it and re-run setup.ps1."
  }
}

Say "Checking prerequisites"
if (-not (Has uv))      { Winget-Install "astral-sh.uv" "uv" }
if (-not (Has ffmpeg))  { Winget-Install "Gyan.FFmpeg" "ffmpeg" }
if (-not (Has git))     { Winget-Install "Git.Git" "git" }
if (-not (Has node))    {
  if (Test-Path "C:\Program Files\nodejs\node.exe") { $env:Path = "C:\Program Files\nodejs;$env:Path" }
  else { Winget-Install "OpenJS.NodeJS.LTS" "Node.js LTS" }
}
"uv:      $(uv --version)"
"ffmpeg:  $((ffmpeg -version | Select-Object -First 1))"
"git:     $(git --version)"
"node:    $(node --version)"

if (Has nvidia-smi) {
  "GPU:     $((nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader) -join '; ')"
} else {
  Write-Warning "No NVIDIA driver found (nvidia-smi missing). Reel Recreator will run on CPU. For an NVIDIA GPU install the driver from https://www.nvidia.com/Download/index.aspx (the CUDA toolkit is NOT needed)."
}

Say "Python 3.11 (user-level, via uv)"
uv python install 3.11

Say "Python environment (pinned, from uv.lock)"
$extras = @("--extra", "paddle")
if ($WithInpaint) { $extras += @("--extra", "inpaint") }
uv sync --frozen @extras
if ($LASTEXITCODE -ne 0) { throw "uv sync failed" }

Say "Verifying PyTorch device"
uv run --no-sync python -c "import torch; d='cuda' if torch.cuda.is_available() else ('mps' if torch.backends.mps.is_available() else 'cpu'); print('torch', torch.__version__, '->', d, torch.cuda.get_device_name(0) if d=='cuda' else '')"

Say "Web UI"
Push-Location ui
npm ci --no-audit --no-fund
npm run build
Pop-Location

if (-not $SkipModels) {
  Say "Model weights (sizes are printed before anything is fetched)"
  $flags = @()
  if ($WithInpaint) { $flags += "--with-inpaint" }
  if ($Yes) { $flags += "--yes" }
  uv run --no-sync reelforge models download @flags
}

Say "reelforge doctor"
uv run --no-sync reelforge doctor

Say "Reel Recreator icon on your desktop"
$s = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) 'Reel Recreator.lnk'))
$s.TargetPath = (Resolve-Path '.venv\Scripts\pythonw.exe').Path
$s.Arguments = '"' + (Resolve-Path 'scripts\Reel Recreator.pyw').Path + '"'
$s.WorkingDirectory = (Get-Location).Path
$s.IconLocation = (Resolve-Path 'src\reelforge\reelforge.ico').Path
$s.Save()
