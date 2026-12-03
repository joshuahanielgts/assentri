$ErrorActionPreference = "Stop"

$RepoRoot = $PSScriptRoot

# 1. Verify Ollama is reachable before starting services.
try {
    $null = Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/tags" -Method Get -TimeoutSec 5 -ErrorAction Stop
} catch {
    Write-Host "ERROR: Ollama is not reachable at http://127.0.0.1:11434/api/tags. Start Ollama before running Assentri." -ForegroundColor Red
    exit 1
}

# 2. Fail if port 8000 is already listening and report the owning PID.
$listening8000 = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue
if ($listening8000) {
    $owningPids = ($listening8000 | Select-Object -ExpandProperty OwningProcess -Unique) -join ", "
    Write-Host "ERROR: Port 8000 is already listening (PID: $owningPids). Stop the existing process before running start.ps1." -ForegroundColor Red
    exit 1
}

$PythonExe = Join-Path $RepoRoot "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $PythonExe)) {
    Write-Host "ERROR: Backend Python not found at $PythonExe" -ForegroundColor Red
    exit 1
}

$NpmCmd = Get-Command npm.cmd -ErrorAction SilentlyContinue
if (-not $NpmCmd) {
    $NpmCmd = Get-Command npm -ErrorAction SilentlyContinue
}
if (-not $NpmCmd) {
    Write-Host "ERROR: npm executable not found on PATH." -ForegroundColor Red
    exit 1
}

# 3. Start backend and frontend in separate windows without shell execution.
Start-Process -FilePath $PythonExe `
    -ArgumentList @("-m", "uvicorn", "app.main:app", "--app-dir", "backend", "--host", "127.0.0.1", "--port", "8000") `
    -WorkingDirectory $RepoRoot

Start-Process -FilePath $NpmCmd.Source `
    -ArgumentList @("--prefix", "frontend", "run", "dev") `
    -WorkingDirectory $RepoRoot

Write-Host "Assentri launched:"
Write-Host "  Backend:  http://127.0.0.1:8000"
Write-Host "  Frontend: http://127.0.0.1:5173"
