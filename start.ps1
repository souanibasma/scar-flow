# SCAR FLOW: one command to install (first time), update and start everything.
#   powershell -ExecutionPolicy Bypass -File start.ps1
# Re-run it after editing .env: it restarts the server with the new configuration.
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$py = Join-Path $root 'backend\.venv\Scripts\python.exe'
function Invoke-Step($label, $block) { Write-Host "  $label" -ForegroundColor DarkGray; & $block; if ($LASTEXITCODE) { Write-Host "  Failed: $label" -ForegroundColor Red; exit 1 } }

if (-not (Get-Command python -ErrorAction SilentlyContinue)) { Write-Host 'Python 3.10 or newer is required: https://www.python.org'; exit 1 }
if (-not (Get-Command npm -ErrorAction SilentlyContinue)) { Write-Host 'Node.js 20 or newer is required: https://nodejs.org'; exit 1 }
$global:LASTEXITCODE = 0
Write-Host 'SCAR FLOW' -ForegroundColor White
if (-not (Test-Path $py)) { Invoke-Step 'Creating the Python environment' { python -m venv (Join-Path $root 'backend\.venv') } }
Invoke-Step 'Checking Python packages' { & $py -m pip install -q --disable-pip-version-check -r (Join-Path $root 'backend\requirements.txt') }
Invoke-Step 'Checking .env' { & $py (Join-Path $root 'scripts\init_env.py') }
Invoke-Step 'Starting the database' { & $py (Join-Path $root 'scripts\local_db.py') start }
Push-Location (Join-Path $root 'backend')
Invoke-Step 'Updating the database structure' { & $py -m alembic upgrade head }
Pop-Location
Push-Location (Join-Path $root 'frontend')
if (-not (Test-Path 'node_modules')) { Invoke-Step 'Installing interface packages' { npm ci --silent } }
$dist = Get-Item 'dist\index.html' -ErrorAction SilentlyContinue
$src = Get-ChildItem 'src', 'index.html', 'package.json', 'vite.config.ts' -Recurse -File | Sort-Object LastWriteTime -Descending | Select-Object -First 1
if (-not $dist -or $src.LastWriteTime -gt $dist.LastWriteTime) { Invoke-Step 'Building the interface' { npm run build --silent } }
Pop-Location
# Stop only a previous SCAR FLOW server, never another program that happens to use the port.
$old = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
if ($old) {
    $cmd = (Get-CimInstance Win32_Process -Filter "ProcessId=$($old.OwningProcess)").CommandLine
    if ($cmd -like '*app.main:app*') { Stop-Process -Id $old.OwningProcess -Force; Start-Sleep 1 } else { Write-Host '  Port 8000 is used by another program. Close it and try again.' -ForegroundColor Red; exit 1 }
}
Write-Host ''
Write-Host '  Open  http://localhost:8000' -ForegroundColor Green
Write-Host '  Press Ctrl+C to stop the server. Data stays in the database.'
Write-Host ''
Set-Location (Join-Path $root 'backend')
& $py -m uvicorn app.main:app --host 127.0.0.1 --port 8000
