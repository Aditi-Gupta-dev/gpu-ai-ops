$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

$Py = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Py)) { $Py = "python" }

Write-Host "[1/3] Ensuring trained ML models are cached..."
& $Py scripts/train_models.py

Write-Host "[2/3] Starting FastAPI backend + Autonomous Multi-Agent Engine on :8000..."
$Backend = Start-Process -FilePath $Py -ArgumentList "-m", "uvicorn", "backend.api.main:app", "--host", "127.0.0.1", "--port", "8000" -PassThru

try {
  Write-Host "[3/3] Starting React Vite frontend on :5173..."
  Set-Location (Join-Path $Root "frontend")
  npm run dev
}
finally {
  if ($Backend -and -not $Backend.HasExited) {
    Stop-Process -Id $Backend.Id -Force
  }
}
