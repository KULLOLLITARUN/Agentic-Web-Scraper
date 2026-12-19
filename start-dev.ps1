# Start script for Markpull
Write-Host "==========================================================" -ForegroundColor DarkYellow
Write-Host "   MARKPULL // AI WEB SCRAPER       " -ForegroundColor Yellow
Write-Host "==========================================================" -ForegroundColor DarkYellow

$ROOT_DIR = $PSScriptRoot

# 1. Clear any foreign virtual environment from current terminal
$env:VIRTUAL_ENV = $null
$env:PYTHONHOME = $null

# Settings (environment variables, all optional):
#   MARKPULL_PORT    backend port, default 8001
#   MARKPULL_PYTHON  full path of the python.exe that has the requirements installed
$port = if ($env:MARKPULL_PORT) { $env:MARKPULL_PORT } else { "8001" }
$env:VITE_BACKEND_URL = "http://localhost:$port"   # where the UI looks for the backend
# Running on your own machine: private addresses (a page on this PC) may be scraped.
# A hosted server leaves this unset, and then they are refused.
if (-not $env:MARKPULL_ALLOW_PRIVATE) { $env:MARKPULL_ALLOW_PRIVATE = "1" }

# Python: MARKPULL_PYTHON, then the project's .venv, then the usual per-user
# Python 3.12 install, then the py launcher.
$pythonExe = "py"
foreach ($candidate in @(
        $env:MARKPULL_PYTHON,
        (Join-Path $ROOT_DIR ".venv\Scripts\python.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"))) {
    if ($candidate -and (Test-Path $candidate)) { $pythonExe = $candidate; break }
}

# 2. Start FastAPI backend (the port the UI and Vite proxy use)
Write-Host "`n[1/2] Starting FastAPI Backend on http://127.0.0.1:$port..." -ForegroundColor Cyan
$backendProcess = Start-Process -FilePath $pythonExe -ArgumentList "-m", "uvicorn", "api.main:app", "--host", "127.0.0.1", "--port", $port -WorkingDirectory $ROOT_DIR -PassThru

# 3. Start Vite React Frontend on Port 5173
Write-Host "[2/2] Starting Vite Frontend on http://localhost:5173..." -ForegroundColor Green
$frontendDir = Join-Path $ROOT_DIR "frontend"
Start-Process -FilePath "npm" -ArgumentList "run", "dev" -WorkingDirectory $frontendDir

# 4. Open the browser once both servers answer, instead of after a fixed sleep
function Wait-Ready($url, $seconds = 60) {
    $deadline = (Get-Date).AddSeconds($seconds)
    while ((Get-Date) -lt $deadline) {
        try { Invoke-WebRequest $url -UseBasicParsing -TimeoutSec 1 | Out-Null; return $true } catch { Start-Sleep -Milliseconds 150 }
    }
    return $false
}
Write-Host "Waiting for both servers..." -ForegroundColor DarkGray
if (-not (Wait-Ready "http://127.0.0.1:$port/health")) { Write-Host "Backend did not answer on $port. Check its window for errors." -ForegroundColor Red }
if (-not (Wait-Ready "http://localhost:5173/")) { Write-Host "UI did not answer on 5173. Check its window for errors." -ForegroundColor Red }
Start-Process "http://localhost:5173"

Write-Host "`n[SUCCESS] System Online:" -ForegroundColor Green
Write-Host "  - UI Workbench: http://localhost:5173" -ForegroundColor White
Write-Host "  - API Swagger:  http://localhost:$port/docs" -ForegroundColor White
Write-Host "`nPress Ctrl+C or close the terminal windows to stop." -ForegroundColor DarkGray