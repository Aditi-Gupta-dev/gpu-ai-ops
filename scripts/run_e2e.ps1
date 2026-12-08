$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path | Split-Path -Parent
Set-Location $Root

$Py = Join-Path $Root ".venv\Scripts\python.exe"
$env:AUTONOMOUS_TICK_INTERVAL_SEC = "2.5"
$env:AUTONOMOUS_BOOT_ENABLED = "true"

$BackendOut = Join-Path $env:TEMP "cw_e2e_backend.out.log"
$BackendErr = Join-Path $env:TEMP "cw_e2e_backend.err.log"
$FrontendOut = Join-Path $env:TEMP "cw_e2e_frontend.out.log"
$FrontendErr = Join-Path $env:TEMP "cw_e2e_frontend.err.log"

$Backend = Start-Process -FilePath $Py `
  -ArgumentList "-m", "uvicorn", "backend.api.main:app", "--host", "127.0.0.1", "--port", "8000" `
  -RedirectStandardOutput $BackendOut -RedirectStandardError $BackendErr -PassThru

$Frontend = Start-Process -FilePath "cmd.exe" `
  -ArgumentList "/c", "cd /d `"$Root\frontend`" && npm run dev" `
  -RedirectStandardOutput $FrontendOut -RedirectStandardError $FrontendErr -PassThru

$ExitCode = 1
try {
  $Ready = $false
  for ($i = 0; $i -lt 45; $i++) {
    Start-Sleep -Seconds 1
    try {
      $b = Invoke-WebRequest -Uri "http://127.0.0.1:8000/api/health" -UseBasicParsing -TimeoutSec 2
      $f = Invoke-WebRequest -Uri "http://127.0.0.1:5173/" -UseBasicParsing -TimeoutSec 2
      if ($b.StatusCode -eq 200 -and $f.StatusCode -eq 200) {
        $Ready = $true
        break
      }
    } catch {
      # keep waiting
    }
  }
  if (-not $Ready) {
    Write-Host "=== BACKEND STDERR ==="
    if (Test-Path $BackendErr) { Get-Content $BackendErr -Tail 40 }
    Write-Host "=== FRONTEND STDERR ==="
    if (Test-Path $FrontendErr) { Get-Content $FrontendErr -Tail 40 }
    throw "Servers did not become ready within 45s"
  }

  Set-Location (Join-Path $Root "frontend")
  & npx playwright test --reporter=list
  $ExitCode = $LASTEXITCODE
}
finally {
  if ($Frontend -and -not $Frontend.HasExited) {
    & taskkill /T /F /PID $Frontend.Id | Out-Null
  }
  if ($Backend -and -not $Backend.HasExited) {
    & taskkill /T /F /PID $Backend.Id | Out-Null
  }
}

exit $ExitCode
