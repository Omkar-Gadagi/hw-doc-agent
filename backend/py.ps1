<#
Run the backend with uv-managed Python 3.12 and the locked dependencies in .pydeps\,
without a virtualenv.

Why: on this Windows machine an Application Control policy (e.g. Smart App Control)
blocks .venv\Scripts\python.exe, which breaks `uv sync` and `uv run`. On other machines
and in CI, plain `uv sync` / `uv run ...` work and this script is not needed.

  .\py.ps1 sync                                  # install/update deps from uv.lock
  .\py.ps1 -m pytest
  .\py.ps1 -m alembic upgrade head
  .\py.ps1 -m uvicorn app.main:app --reload
  .\py.ps1 -m app.worker
  .\py.ps1 -m ruff check .

After editing dependencies in pyproject.toml: `uv lock`, then `.\py.ps1 sync`.
#>
$ErrorActionPreference = "Continue"
$backend = $PSScriptRoot
$deps = Join-Path $backend ".pydeps"

# Ask uv from outside the project so it doesn't try to inspect a project venv.
Push-Location $HOME
$python = (uv python find --managed-python --no-project 3.12 2>$null | Select-Object -Last 1)
Pop-Location
if (-not $python -or -not (Test-Path $python)) {
    Write-Error "No uv-managed Python 3.12 found. Run: uv python install 3.12"
    exit 1
}

if ($args.Count -ge 1 -and $args[0] -eq "sync") {
    $req = Join-Path ([IO.Path]::GetTempPath()) "hwdoc-requirements.txt"
    Push-Location $backend
    uv export --frozen --all-groups --no-emit-project --format requirements.txt -o $req --quiet
    $code = $LASTEXITCODE
    Pop-Location
    if ($code -ne 0) { exit $code }
    if (Test-Path $deps) { Remove-Item -Recurse -Force $deps }
    # SQLAlchemy's optional compiled speed-ups (*.pyd) can also be blocked by the policy, so
    # install its pure-Python build (an official SQLAlchemy build option; same behaviour).
    $env:DISABLE_SQLALCHEMY_CEXT = "1"
    uv pip install --python $python --target $deps --no-binary sqlalchemy -r $req
    exit $LASTEXITCODE
}

if (-not (Test-Path $deps)) {
    Write-Error "Dependencies not installed. Run: .\py.ps1 sync"
    exit 1
}

$env:PYTHONPATH = "$deps;$backend"
Push-Location $backend
try {
    & $python @args
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
