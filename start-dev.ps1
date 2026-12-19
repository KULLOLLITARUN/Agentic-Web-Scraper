# Start script for Markpull
Write-Host "==========================================================" -ForegroundColor DarkYellow
Write-Host "   MARKPULL // AI WEB SCRAPER       " -ForegroundColor Yellow
Write-Host "==========================================================" -ForegroundColor DarkYellow

$ROOT_DIR = $PSScriptRoot

# 1. Clear any foreign virtual environment from current terminal
$env:VIRTUAL_ENV = $null
$env:PYTHONHOME = $null

$pythonExe = "C:\Users\Kullo\AppData\Local\Programs\Python\Python312\python.exe"
if (-not (Test-Path $pythonExe)) {
    $pythonExe = "py"
}

# 2. Start FastAPI backend on Port 8001 (the port the UI and Vite proxy use)
Write-Host "`n[1/2] Starting FastAPI Backend on http://127.0.0.1:8001..." -ForegroundColor Cyan
$backendProcess = Start-Process -FilePath $pythonExe -ArgumentList "-m", "uvicorn", "api.main:app", "--host", "127.0.0.1", "--port", "8001" -WorkingDirectory $ROOT_DIR -PassThru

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
if (-not (Wait-Ready "http://127.0.0.1:8001/health")) { Write-Host "Backend did not answer on 8001. Check its window for errors." -ForegroundColor Red }
if (-not (Wait-Ready "http://localhost:5173/")) { Write-Host "UI did not answer on 5173. Check its window for errors." -ForegroundColor Red }
Start-Process "http://localhost:5173"

Write-Host "`n[SUCCESS] System Online:" -ForegroundColor Green
Write-Host "  - UI Workbench: http://localhost:5173" -ForegroundColor White
Write-Host "  - API Swagger:  http://localhost:8001/docs" -ForegroundColor White
Write-Host "`nPress Ctrl+C or close the terminal windows to stop." -ForegroundColor DarkGray