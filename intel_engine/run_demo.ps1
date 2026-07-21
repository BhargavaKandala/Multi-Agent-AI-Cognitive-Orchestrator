# Launches the Autonomous Research Engine console.
# Single process: FastAPI serves both the API and the UI.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
Write-Host "`n  Autonomous Research Engine -> http://127.0.0.1:8000`n" -ForegroundColor Cyan
Start-Process "http://127.0.0.1:8000"
& "$PSScriptRoot\venv\Scripts\python.exe" -m uvicorn api:app --host 127.0.0.1 --port 8000
