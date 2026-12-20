# Share Markpull from this PC through a Cloudflare quick tunnel.
#
# One server holds both the web page and the API. Visitors bring their own AI key.
# The tunnel gives a public https address that changes every time this script runs.
# Close this window (or press Ctrl+C) to stop sharing. See docs/hosting.md.
#
# Settings (environment variables, all optional):
#   MARKPULL_PORT         local port, default 8001
#   MARKPULL_PYTHON       full path of the python.exe that has the requirements installed
#   MARKPULL_CLOUDFLARED  full path of cloudflared.exe
#   VITE_KEY_LINK         a "get a free key" link shown on the key screen
#   MARKPULL_MAX_CONCURRENT, MARKPULL_QUEUE_MAX, MARKPULL_RATE_REQUESTS, MARKPULL_RATE_WINDOW,
#   MARKPULL_SCRAPE_TIMEOUT   see docs/hosting.md

$ErrorActionPreference = "Stop"
$ROOT_DIR = $PSScriptRoot
$env:VIRTUAL_ENV = $null
$env:PYTHONHOME = $null

$port = if ($env:MARKPULL_PORT) { $env:MARKPULL_PORT } else { "8001" }

# Find python (same order as start-dev.ps1) and cloudflared.
$pythonExe = "py"
foreach ($candidate in @(
        $env:MARKPULL_PYTHON,
        (Join-Path $ROOT_DIR ".venv\Scripts\python.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"))) {
    if ($candidate -and (Test-Path $candidate)) { $pythonExe = $candidate; break }
}
$cloudflared = $null
foreach ($candidate in @($env:MARKPULL_CLOUDFLARED, (Join-Path $env:USERPROFILE "tools\cloudflared\cloudflared.exe"))) {
    if ($candidate -and (Test-Path $candidate)) { $cloudflared = $candidate; break }
}
if (-not $cloudflared) {
    $found = Get-Command cloudflared -ErrorAction SilentlyContinue
    if ($found) { $cloudflared = $found.Source }
}
if (-not $cloudflared) {
    Write-Host "cloudflared was not found. Download cloudflared-windows-amd64.exe from" -ForegroundColor Red
    Write-Host "https://github.com/cloudflare/cloudflared/releases, save it as" -ForegroundColor Red
    Write-Host "$env:USERPROFILE\tools\cloudflared\cloudflared.exe (or set MARKPULL_CLOUDFLARED)." -ForegroundColor Red
    exit 1
}

# 1. Build the web page for visitors: the hosted version, talking to the server it came from.
Write-Host "[1/3] Building the web page (hosted version)..." -ForegroundColor Cyan
$env:VITE_PUBLIC = "1"
$env:VITE_BACKEND_URL = "same-origin"
Push-Location (Join-Path $ROOT_DIR "frontend")
try {
    & npx vite build --outDir dist-public --emptyOutDir
    if ($LASTEXITCODE -ne 0) { throw "The web page did not build." }
} finally { Pop-Location }

# 2. Start the server in public mode.
$env:MARKPULL_PUBLIC = "1"
$env:MARKPULL_FRONTEND_DIR = Join-Path $ROOT_DIR "frontend\dist-public"
$env:MARKPULL_ALLOW_PRIVATE = $null   # never on a shared server (it is ignored in public mode anyway)
# Exactly one proxy (the tunnel) sits in front, and it adds the visitor's real address
# as the last X-Forwarded-For entry (checked with a real tunnel), so visitors are told apart.
$env:MARKPULL_TRUST_PROXY = "1"
Write-Host "[2/3] Starting the server on http://127.0.0.1:$port ..." -ForegroundColor Cyan
$server = Start-Process -FilePath $pythonExe -ArgumentList "-m", "uvicorn", "api.main:app", "--host", "127.0.0.1", "--port", $port -WorkingDirectory $ROOT_DIR -PassThru -WindowStyle Minimized

function Wait-Ready($url, $seconds = 60) {
    $deadline = (Get-Date).AddSeconds($seconds)
    while ((Get-Date) -lt $deadline) {
        try { Invoke-WebRequest $url -UseBasicParsing -TimeoutSec 1 | Out-Null; return $true } catch { Start-Sleep -Milliseconds 200 }
    }
    return $false
}

$tunnel = $null
try {
    if (-not (Wait-Ready "http://127.0.0.1:$port/health")) { throw "The server did not answer on port $port." }

    # 3. Open the tunnel and read its public address from its log.
    Write-Host "[3/3] Opening the tunnel..." -ForegroundColor Cyan
    $log = Join-Path $env:TEMP "markpull-tunnel.log"
    Remove-Item $log -ErrorAction SilentlyContinue
    $tunnel = Start-Process -FilePath $cloudflared -ArgumentList "tunnel", "--no-autoupdate", "--url", "http://127.0.0.1:$port" -RedirectStandardError $log -PassThru -WindowStyle Hidden
    $address = $null
    $deadline = (Get-Date).AddSeconds(45)
    while (-not $address -and (Get-Date) -lt $deadline) {
        Start-Sleep -Milliseconds 500
        if ($tunnel.HasExited) { throw "The tunnel stopped. Its log is $log" }
        if (Test-Path $log) {
            $m = Select-String -Path $log -Pattern "https://[a-z0-9-]+\.trycloudflare\.com" | Select-Object -First 1
            if ($m) { $address = $m.Matches[0].Value }
        }
    }
    if (-not $address) { throw "No tunnel address appeared. Its log is $log" }

    Write-Host "`n[ONLINE] Share this address:" -ForegroundColor Green
    Write-Host "  $address" -ForegroundColor White
    Write-Host "`nIt changes next time. Visitors add their own AI key; your .env key is never used for them." -ForegroundColor DarkGray
    Write-Host "Keep this window open. Press Ctrl+C to stop sharing." -ForegroundColor DarkGray
    Wait-Process -Id $tunnel.Id
} finally {
    if ($tunnel -and -not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -ErrorAction SilentlyContinue }
    if ($server -and -not $server.HasExited) { Stop-Process -Id $server.Id -Force -ErrorAction SilentlyContinue }
}
