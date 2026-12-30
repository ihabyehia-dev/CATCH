
$ErrorActionPreference = 'Stop'

$root = $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
$frontend = Join-Path $root 'frontend'
$website = 'http://127.0.0.1:5173'

function Test-Port {
    param([int]$Port)

    return [bool](
        Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    )
}

function Wait-ForWebsite {
    param([string]$Url)

    for ($i = 0; $i -lt 60; $i++) {
        try {
            $response = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 2

            if ($response.StatusCode -eq 200) {
                return $true
            }
        }
        catch {
            Start-Sleep -Milliseconds 500
        }
    }

    return $false
}

Write-Host ''
Write-Host '========================================' -ForegroundColor Yellow
Write-Host '           CATCH LAUNCHER' -ForegroundColor Yellow
Write-Host '========================================' -ForegroundColor Yellow
Write-Host ''

if (-not (Test-Path $python)) {
    throw "Python environment missing: $python"
}

if (-not (Test-Path (Join-Path $frontend 'node_modules'))) {
    throw 'Frontend dependencies missing. Run npm.cmd install inside frontend.'
}

Write-Host '[1/4] Checking Ollama...' -ForegroundColor Cyan

if (-not (Test-Port 11434)) {
    $ollama = Get-Command ollama -ErrorAction SilentlyContinue

    if (-not $ollama) {
        throw 'Ollama is not installed or not available on PATH.'
    }

    Start-Process -FilePath $ollama.Source -ArgumentList 'serve' -WindowStyle Hidden
}

Write-Host '[2/4] Checking FastAPI backend...' -ForegroundColor Cyan

if (-not (Test-Port 8000)) {
    Start-Process `
        -FilePath $python `
        -ArgumentList '-m uvicorn catch.web.app:app --app-dir src --host 127.0.0.1 --port 8000 --reload --reload-dir src' `
        -WorkingDirectory $root `
        -WindowStyle Hidden
}

Write-Host '[3/4] Checking React frontend...' -ForegroundColor Cyan

if (-not (Test-Port 5173)) {
    $npm = (Get-Command npm.cmd -ErrorAction Stop).Source

    Start-Process `
        -FilePath $npm `
        -ArgumentList 'run dev -- --host 127.0.0.1 --port 5173' `
        -WorkingDirectory $frontend `
        -WindowStyle Hidden
}

Write-Host '[4/4] Waiting for CATCH...' -ForegroundColor Cyan

if (-not (Wait-ForWebsite $website)) {
    throw 'CATCH website did not become ready. Check the backend and frontend processes.'
}

Start-Process $website

Write-Host ''
Write-Host 'CATCH launched successfully!' -ForegroundColor Green
Write-Host "Website: $website" -ForegroundColor Green
Write-Host ''
