# SafeRoute AI — Local Dev Launcher (starts backend first, waits for /health, then starts frontend)
# Usage:  powershell -ExecutionPolicy Bypass -File .\start_dev.ps1

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path

Write-Host "Starting SafeRoute AI Backend on http://127.0.0.1:8000 ..." -ForegroundColor Cyan
$env:SNAPSHOT_PATH = Join-Path $Root "data\runtime\osm_csn_drive.json"
Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$Root\backend'; `$env:SNAPSHOT_PATH='$Root\data\runtime\osm_csn_drive.json'; .\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000"

Write-Host "Waiting for backend /api/v1/health ..." -ForegroundColor Yellow
$ready = $false
for ($i = 0; $i -lt 30; $i++) {
    try {
        $resp = Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/v1/health" -TimeoutSec 2
        if ($resp.status -eq "ok") {
            $ready = $true
            break
        }
    } catch {
        Start-Sleep -Milliseconds 500
    }
}

if (-not $ready) {
    Write-Host "Backend did not respond yet. Check the backend terminal for errors." -ForegroundColor Red
} else {
    Write-Host "Backend ready! ($($resp.node_count) nodes, $($resp.edge_count) edges)" -ForegroundColor Green
}

Write-Host "Starting SafeRoute AI Frontend on http://localhost:5173 ..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$Root\frontend'; npm run dev"
