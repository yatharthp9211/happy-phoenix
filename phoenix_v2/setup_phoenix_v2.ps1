<#
.SYNOPSIS
  One-click setup for PHOENIX v2 on Windows 11 (6 GB VRAM RTX 4050 + 16 GB DDR5).
  Creates an isolated venv at phoenix_v2\.venv so your global CUDA PyTorch stays untouched.
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\phoenix_v2\setup_phoenix_v2.ps1 -Brain twil
#>
param(
    [ValidateSet("twil", "dolphin", "qwen35")]
    [string]$Brain = "twil",
    [string]$BrainRevision = "main",
    [string]$VisionRevision = "main"
)

$ErrorActionPreference = "Stop"
Write-Host "=== PHOENIX v2 Setup (6 GB VRAM Split Architecture) ===" -ForegroundColor Cyan

$VenvDir = Join-Path $PSScriptRoot ".venv"
$VenvPy  = Join-Path $VenvDir "Scripts\python.exe"
$VenvPip = Join-Path $VenvDir "Scripts\pip.exe"

# 1. Create isolated venv so global CUDA PyTorch (torch+cu124) is never clobbered
if (-not (Test-Path $VenvPy)) {
    Write-Host "[1/5] Creating isolated venv at $VenvDir ..." -ForegroundColor Green
    python -m venv $VenvDir
}

# 2. Install pinned CPU-only PyTorch (0 GB VRAM for Julia) + exact pinned PHOENIX v2 dependencies
Write-Host "[2/5] Installing pinned CPU-only PyTorch and PHOENIX v2 dependencies..." -ForegroundColor Green
& $VenvPip install "torch==2.16.0+cpu" --index-url https://download.pytorch.org/whl/cpu
& $VenvPip install -r "$PSScriptRoot\requirements_v2.txt"

# 3. Install Playwright Chromium browser
Write-Host "[3/5] Installing Playwright Chromium..." -ForegroundColor Green
& $VenvPy -m playwright install chromium

# 4. Download GPU Brain + CPU Vision Sidecar (model + mmproj) via huggingface_hub
New-Item -ItemType Directory -Force -Path "$PSScriptRoot\models\brain", "$PSScriptRoot\models\vision", "$PSScriptRoot\models\julia" | Out-Null

$BrainRepo = if ($Brain -eq "twil") { "mradermacher/TwIL-8B-i1-GGUF" }
             elseif ($Brain -eq "dolphin") { "dphn/Dolphin3.0-Llama3.1-8B-GGUF" }
             else { "bartowski/Qwen_Qwen3.5-9B-GGUF" }

$BrainPattern = if ($Brain -eq "twil") { "*Q3_K_M*.gguf" }
                elseif ($Brain -eq "dolphin") { "*Q3_K_M*.gguf" }
                else { "*IQ3_M*.gguf" }

if ($BrainRevision -eq "main" -or $VisionRevision -eq "main") {
    Write-Warning "Using mutable branch revision ('main'). Pass -BrainRevision <commit-sha> and -VisionRevision <commit-sha> for reproducible immutable downloads."
}

Write-Host "[4/5] Downloading GPU Brain ($BrainRepo @ $BrainRevision :: $BrainPattern)..." -ForegroundColor Green
& $VenvPy -c "from huggingface_hub import snapshot_download; snapshot_download('$BrainRepo', revision='$BrainRevision', allow_patterns=['$BrainPattern'], local_dir=r'$PSScriptRoot\models\brain')"

Write-Host "[5/5] Downloading CPU Vision Sidecar (adriandj3/Liquid-Fusion-VL-2B-GGUF @ $VisionRevision + mmproj)..." -ForegroundColor Green
& $VenvPy -c "from huggingface_hub import snapshot_download; snapshot_download('adriandj3/Liquid-Fusion-VL-2B-GGUF', revision='$VisionRevision', allow_patterns=['*Q4_K_M*.gguf', '*mmproj*.gguf'], local_dir=r'$PSScriptRoot\models\vision')"

if (Test-Path "C:\python projects\fine_tuned_julia_mind2web\model.safetensors") {
    Write-Host "Using existing local Julia model at C:\python projects\fine_tuned_julia_mind2web" -ForegroundColor Cyan
} else {
    Write-Host "Note: Local Julia path not readable in current shell; skipping duplicate download (config.py checks C:\python projects\fine_tuned_julia_mind2web automatically)." -ForegroundColor Yellow
}

Write-Host "`nSetup complete! Run:" -ForegroundColor Cyan
Write-Host "  .\phoenix_v2\.venv\Scripts\python.exe -m phoenix_v2.main --self-check" -ForegroundColor White
Write-Host "  .\phoenix_v2\.venv\Scripts\python.exe -m phoenix_v2.main --ui" -ForegroundColor White
