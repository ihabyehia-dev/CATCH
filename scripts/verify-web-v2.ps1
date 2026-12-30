param([switch]$Full)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { throw 'CATCH virtual environment is missing. Expected .venv\Scripts\python.exe.' }
Push-Location $root
try {
    Write-Host 'Checking Python syntax...'
    & $python -m py_compile 'src\catch\web\app.py'
    if ($LASTEXITCODE -ne 0) { throw 'Python syntax check failed.' }
    $targets = @('tests\test_web_v2_management.py', 'tests\test_runtime_models.py', 'tests\test_config.py', 'tests\test_parser.py')
    if ($Full) { $targets = @('tests') }
    Write-Host 'Running Python tests...'
    & $python -m pytest -q @targets
    if ($LASTEXITCODE -ne 0) { throw 'Python regression tests failed.' }
    Push-Location (Join-Path $root 'frontend')
    try {
        Write-Host 'Building the React frontend...'
        & npm.cmd run build
        if ($LASTEXITCODE -ne 0) { throw 'Frontend production build failed.' }
    }
    finally { Pop-Location }
    Write-Host 'Checking modified repository paths...'
    git status --short -- src/catch/web/app.py frontend/src/App.tsx tests/test_web_v2_management.py pyproject.toml docs/WEB_V2_INTEGRATED.md scripts/verify-web-v2.ps1
    Write-Host 'Local targeted verification completed. Live Docker, Ollama, and browser checks remain separate.'
}
finally { Pop-Location }
